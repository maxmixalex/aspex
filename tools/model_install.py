#!/usr/bin/env python3
"""Install or update Runtime through the original ARM updater in EmuGII.

A new NAND copy is created from a stopped seed. The original updater receives
normal firmware-write requests for its three system drives; the user data drive
is not formatted. Use model_checkpoint.py before updating a valuable model.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import traceback
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import TextIO

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from firmware.sb_gate import inspect
from tools import usb_updater
from tools.json_data import list_value, object_value, str_value
from tools.model_checkpoint import NAND_BYTES, digest, source_stream, stream_copy
from tools.model_identity import check_model
from tools.model_protocol import QMP, RSP, port
from tools.run_resources import admit_run, atomic_json, check_reserve

ROOT = Path(__file__).resolve().parents[1]

UPDATER_SHA256 = "471915a767d1cbe4f9c1f0f919fef84984862eeb3568094c3173d09280c062b2"


def save(path: Path, value: object) -> None:
    atomic_json(path, value)


def qemu_host_command(
    binary: Path, library_path: Path | None, report: dict[str, object]
) -> list[str]:
    """Use the supplied Linux loader with its libc when a bundle provides it."""
    if library_path:
        library_path = library_path.resolve(strict=True)
        for name in ("ld-linux-x86-64.so.2", "ld-musl-x86_64.so.1"):
            loader = library_path / name
            if loader.is_file():
                report["host_loader"] = {"path": str(loader), "sha256": digest(loader)}
                return [str(loader), "--library-path", str(library_path), str(binary)]
    return [str(binary)]


@contextmanager
def wire_log(out: Path) -> Iterator[TextIO]:
    # Complete packet traces are on the transfer's critical path. Preserve
    # every record while keeping compression work bounded and inexpensive.
    with gzip.open(out / "rsp-wire.jsonl.gz", "wt", compresslevel=1) as stream:
        yield stream


class LoggedRSP(RSP):
    def __init__(self, tcp_port: int, out: Path) -> None:
        self.output_directory = out
        check_reserve(out)
        self._resources = ExitStack()
        self.log = self._resources.enter_context(wire_log(out))
        self.seq = 0
        try:
            super().__init__(tcp_port)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        self._resources.close()

    def record(self, direction: str, body: str) -> None:
        if self.seq % 4096 == 0:
            check_reserve(self.output_directory)
        self.seq += 1
        self.log.write(json.dumps({"seq": self.seq, "direction": direction, "body": body}) + "\n")

    def send(self, body: str) -> None:
        self.record("tx", body)
        return super().send(body)

    def receive(self, timeout: float = 10) -> str:
        body = super().receive(timeout)
        self.record("rx", body)
        return body


def dispatch_updater(
    rsp: RSP, sections: Mapping[str, bytes], gate: Mapping[str, object], report: dict[str, object]
) -> None:
    """Execute real SB host CALL/JUMP commands using the existing ROM model."""
    boot = next(
        item
        for value in list_value(gate["sections"], "sections")
        if (item := object_value(value, "section"))["id"] == gate["first_boot_section_id"]
    )
    host, offset = sections[str_value(boot["name"], "section.name")], 0
    boot_events = list_value(report["boot_events"], "boot_events")
    while offset < len(host):
        opcode = host[offset + 1]
        address, size, argument = struct.unpack_from("<III", host, offset + 4)
        offset += 16
        if opcode == 2:
            rsp.write(address, host[offset : offset + size])
            offset += (size + 15) // 16 * 16
        elif opcode == 3:
            rsp.write(address, (struct.pack("<I", argument) * (size // 4 + 1))[:size])
        elif opcode in (4, 5):
            rsp.putreg(25, (rsp.reg(25) & ~32) | (32 if address & 1 else 0))
            rsp.putreg(0, argument)
            rsp.putreg(15, address & ~1)
            if opcode == 5:
                rsp.putreg(13, 0x7F000)
                rsp.putreg(14, 0xFFFF0000)
                if rsp.command("Z1,ffff0000,2") != "OK":
                    raise RuntimeError("Cannot observe the real SB CALL return")
            event: dict[str, object] = {"op": opcode, "entry": address, "before": rsp.registers()}
            boot_events.append(event)
            event["execution"] = rsp.run(3)
            event["after"] = rsp.registers()
            if opcode == 5:
                if rsp.reg(15) != 0xFFFF0000:
                    raise RuntimeError("Original SB CALL did not return normally")
                if rsp.command("z1,ffff0000,2") != "OK":
                    raise RuntimeError("Cannot release SB CALL return observer")
            else:
                return
        elif opcode != 0:
            raise ValueError(f"Unsupported host opcode {opcode}")
    raise ValueError("Original updater did not contain a JUMP")


def main(
    argv: Sequence[str] | None = None,
    *,
    session_runner: Callable[[RSP, Path, str, Path], dict[str, object]] = usb_updater.session,
    report_metadata: Mapping[str, object] | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--firmware", type=Path, required=True)
    parser.add_argument("--updater", type=Path, required=True)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument(
        "--binary-receipt",
        type=Path,
        help="Explicit complete rebuild receipt for the current vendor model",
    )
    parser.add_argument(
        "--seed",
        type=Path,
        required=True,
        help="Stopped raw/gzip NAND; copied and never overwritten",
    )
    parser.add_argument(
        "--out", type=Path, required=True, help="New directory for NAND and execution evidence"
    )
    parser.add_argument(
        "--library-path", type=Path, help="Optional directory containing EmuGII shared libraries"
    )
    parser.add_argument(
        "--nand-profile",
        choices=("k9f1g08u0d-cs0", "h27u1g8f2b-cs0"),
        default="k9f1g08u0d-cs0",
    )
    parser.add_argument(
        "--chip-id",
        type=lambda value: int(value, 0),
        choices=(0x37B00000, 0x37B00001, 0x37B00002),
    )
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args(argv)
    args.firmware = args.firmware.resolve(strict=True)
    args.updater = args.updater.resolve(strict=True)
    args.binary = args.binary.resolve(strict=True)
    args.seed = args.seed.resolve(strict=True)
    out = args.out.resolve()
    try:
        identity = check_model(args.binary, args.binary_receipt)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    qemu_sha256 = identity["binary_sha256"]
    if digest(args.updater) != UPDATER_SHA256:
        parser.error("The original Rev19148 updater has a different SHA-256")
    gate: dict[str, object] = {}
    firmware_gate: dict[str, object] = {}
    sections = inspect(args.updater.read_bytes(), gate)
    inspect(args.firmware.read_bytes(), firmware_gate)
    source_sha = digest(args.seed)
    out.mkdir(parents=True, exist_ok=False)
    host_budget = admit_run(out)
    nand = out / "nand-working.bin"
    with source_stream(args.seed) as source, nand.open("xb") as target:
        size, initial_sha = stream_copy(source, target)
    if size != NAND_BYTES or digest(args.seed) != source_sha:
        raise ValueError("Seed changed while creating the working NAND")
    nand_record: dict[str, object] = {
        "path": str(nand),
        "before_sha256": initial_sha,
        "bytes": size,
    }
    report: dict[str, object] = {
        "schema": "aspex.runtime.model-install.v1",
        "classification": "original ARM updater in EmuGII functional ROM/USB model",
        "physical_device_test": False,
        "candidate_sha256": digest(args.firmware),
        "updater_sha256": digest(args.updater),
        "qemu_sha256": qemu_sha256,
        "qemu_model": identity["model_name"],
        "qemu_identity": identity,
        "model_hardware": {"nand_profile": args.nand_profile, "chip_id": args.chip_id},
        "seed_sha256": source_sha,
        "host_budget": host_budget,
        "nand": nand_record,
        "gate": gate,
        "candidate_gate": firmware_gate,
        "boot_events": [],
        "data_volume_formatted": False,
        "input_seed_overwritten": False,
        "sources": {
            str(path.relative_to(ROOT)): digest(path)
            for path in [
                Path(__file__),
                ROOT / "tools/model_protocol.py",
                ROOT / "tools/usb_updater.py",
                ROOT / "tools/usb_journal.py",
                ROOT / "firmware/sb_gate.py",
                ROOT / "firmware/updater_metadata.json",
                ROOT / "tools/model_identity.py",
                ROOT / "emulator/sources.lock.json",
            ]
        },
    }
    if report_metadata:
        report["deployment"] = report_metadata
    gdb_port, qmp_port = port(), port()
    command = [
        *qemu_host_command(args.binary, args.library_path, report),
        "-accel",
        "tcg,tb-size=64",
        "-M",
        "stmp3770,boot-lcd-rs=1,boot-lcd-data=6",
        "-S",
        "-display",
        "none",
        "-monitor",
        "none",
        "-serial",
        "file:" + str(out / "serial.log"),
        "-qmp",
        f"tcp:127.0.0.1:{qmp_port},server=on,wait=off",
        "-gdb",
        f"tcp:127.0.0.1:{gdb_port}",
        "-global",
        f"stmp3770-gpmi.nand-profile={args.nand_profile}",
        "-global",
        "stmp3770-lradc.battery-adc-code=2100",
        "-global",
        "stmp3770-power.vbus-present=on",
        "-global",
        "stmp3770-usbphy.host-connected=on",
        "-drive",
        f"file={nand},if=none,format=raw",
    ]
    if args.chip_id is not None:
        command.extend(["-global", f"stmp3770-digctl.chip-id={args.chip_id:#x}"])
    report["qemu_command"] = command
    save(out / "run.json", report)
    environment = os.environ.copy()
    if args.library_path:
        environment["LD_LIBRARY_PATH"] = str(args.library_path.resolve())
    process: subprocess.Popen[bytes] | None = None
    rsp: LoggedRSP | None = None
    qmp: QMP | None = None
    try:
        with (out / "stderr.log").open("wb") as errors:
            process = subprocess.Popen(
                command, env=environment, stdout=subprocess.DEVNULL, stderr=errors
            )
            qmp = QMP(qmp_port, process)
            rsp = LoggedRSP(gdb_port, out)
            dispatch_updater(rsp, sections, gate, report)
            operation = "verify-firmware" if args.verify_only else "write-firmware"
            session = session_runner(rsp, out, operation, args.firmware)
            report["usb_session"] = session
            if session["first_failure"] is not None:
                raise RuntimeError(session["first_failure"])
            transfers = [
                object_value(value, "firmware transfer")
                for value in list_value(session["firmware_transfers"], "firmware_transfers")
            ]
            if len(transfers) != 3 or not all(
                item["matches_input"]
                and item["original_bytes_sha256"] == report["candidate_sha256"]
                for item in transfers
            ):
                raise RuntimeError("Three system-drive replicas were not verified")
            report["status"] = "verified" if args.verify_only else "installed-and-readback-verified"
            qmp.command("quit")
            if qmp.shutdown_fragment is not None:
                report["qmp_shutdown_fragment_hex"] = qmp.shutdown_fragment.hex()
            process.wait(timeout=10)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as error:
        report["error"] = repr(error)
        report["traceback"] = traceback.format_exc()
        print(report["traceback"], flush=True)
    finally:
        report["process_exit_before_cleanup"] = process.poll() if process else None
        if process and process.poll() is None:
            report["host_cleanup_action"] = "terminate"
            process.terminate()
            process.wait(timeout=10)
        report["exit_code"] = process.returncode if process else None
        if rsp:
            rsp.close()
        nand_record["after_sha256"] = digest(nand)
        report["seed_unchanged"] = digest(args.seed) == source_sha
        raw_log = out / "usb-session.json"
        if raw_log.exists():
            compressed = out / "usb-session.json.gz"
            raw_digest = digest(raw_log)
            with (
                raw_log.open("rb") as source,
                gzip.open(compressed, "wb", compresslevel=1) as target,
            ):
                shutil.copyfileobj(source, target)
            with gzip.open(compressed, "rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != raw_digest:
                    raise ValueError("USB log compression changed its contents")
            report["usb_log"] = {
                "path": compressed.name,
                "raw_sha256": raw_digest,
                "gzip_sha256": digest(compressed),
            }
            session = object_value(report.get("usb_session", {}), "usb_session")
            report["usb_session"] = {
                key: session[key]
                for key in (
                    "first_failure",
                    "firmware_transfers",
                    "completed_operation",
                    "write_input",
                )
                if key in session
            }
            raw_log.unlink()
        save(out / "run.json", report)
    print(json.dumps({key: report.get(key) for key in ("status", "error", "nand")}))
    return int("error" in report or not report["seed_unchanged"])


if __name__ == "__main__":
    raise SystemExit(main())
