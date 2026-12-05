#!/usr/bin/env python3
"""Boot a copied EmuGII NAND and replay normal front-panel actions.

JSON lines on stdin contain actions such as key:2 or click:apps, a label,
optional wait seconds, and quit. Screens and the exact action log are retained.
"""

import argparse
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import traceback
from PIL import Image

from model_install import LoggedRSP, dispatch_updater, inspect, save, qemu_host_command
from model_identity import check_model
from model_protocol import QMP, port
from model_checkpoint import digest, source_stream, stream_copy

BUTTONS = {
    "apps": (188, 587),
    "symb": (88, 525),
    "plot": (188, 525),
    "num": (288, 525),
    "home": (88, 587),
}


class BootRSP(LoggedRSP):
    sealed = False
    last_guest_write = 0

    def send(self, body):
        if body.startswith(("M", "X", "P", "G")):
            if self.sealed:
                raise RuntimeError("UI replay does not write guest memory or registers")
            self.last_guest_write = self.seq + 1
        return super().send(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("firmware", "seed", "binary", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--library-path", type=Path)
    parser.add_argument(
        "--binary-receipt",
        type=Path,
        help="Explicit complete rebuild receipt for the current vendor model",
    )
    parser.add_argument("--commands", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    try:
        identity = check_model(args.binary, args.binary_receipt)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    qemu_sha256 = identity["binary_sha256"]
    gate = {}
    sections = inspect(args.firmware.read_bytes(), gate)
    seed_hash = digest(args.seed)
    out.mkdir(parents=True, exist_ok=False)
    nand = out / "nand-working.bin"
    with source_stream(args.seed) as source, nand.open("xb") as target:
        size, raw_seed_hash = stream_copy(source, target)
    report = {
        "schema": "aspex.model-ui-replay.v1",
        "physical_device_test": False,
        "firmware_sha256": digest(args.firmware),
        "qemu_sha256": qemu_sha256,
        "qemu_model": identity["model_name"],
        "qemu_identity": identity,
        "seed_sha256": seed_hash,
        "initial_nand_sha256": raw_seed_hash,
        "nand_bytes": size,
        "boot_events": [],
        "commands": [],
        "actions": [],
        "screens": [],
    }
    gp, qp = port(), port()
    command = qemu_host_command(args.binary.resolve(), args.library_path, report) + [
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
        f"tcp:127.0.0.1:{qp},server=on,wait=off",
        "-gdb",
        f"tcp:127.0.0.1:{gp}",
        "-global",
        "stmp3770-gpmi.nand-profile=k9f1g08u0d-cs0",
        "-drive",
        f"file={nand},if=none,format=raw",
    ]
    report["qemu_command"] = command
    environment = os.environ.copy()
    if args.library_path:
        environment["LD_LIBRARY_PATH"] = str(args.library_path.resolve())
    process = rsp = qmp = None
    try:
        with (out / "stderr.log").open("wb") as errors:
            process = subprocess.Popen(
                command, env=environment, stdout=subprocess.DEVNULL, stderr=errors
            )
            qmp = QMP(qp, process)
            rsp = BootRSP(gp, out)
            dispatch_updater(rsp, sections, gate, report)
            rsp.sealed = True
            report["last_allowed_guest_write_wire_seq"] = rsp.last_guest_write
            report["post_jump_write_guard_enabled"] = True
            rsp.run(6)

            def screen(label):
                path = out / f"screen-{len(report['screens']):03}.ppm"
                qmp.command("screendump", filename=str(path))
                raw_sha = digest(path)
                Image.open(path).save(path.with_suffix(".png"))
                with path.open("rb") as source, gzip.open(str(path) + ".gz", "wb") as target:
                    shutil.copyfileobj(source, target)
                path.unlink()
                record = {
                    "label": label,
                    "png": path.with_suffix(".png").name,
                    "raw_ppm_sha256": raw_sha,
                }
                report["screens"].append(record)
                save(out / "run.json", report)
                return record

            def counter():
                raw = rsp.command("m8001c0c0,4")
                if len(raw) != 8:
                    raise RuntimeError("Virtual microsecond counter is unavailable")
                return int.from_bytes(bytes.fromhex(raw), "little")

            def wait_us(microseconds):
                start = counter()
                deadline = time.monotonic() + 30
                while (counter() - start) & 0xFFFFFFFF < microseconds:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Front-panel wait exceeded host timeout")
                    rsp.run(0.025)
                return (counter() - start) & 0xFFFFFFFF

            def action(value):
                kind, name = value.split(":", 1)
                if kind == "key":

                    def event(down):
                        return [
                            {
                                "type": "key",
                                "data": {"down": down, "key": {"type": "qcode", "data": name}},
                            }
                        ]
                elif kind == "click":
                    x, y = BUTTONS[name]

                    def event(down):
                        return [
                            {"type": "abs", "data": {"axis": "x", "value": round(x * 32767 / 575)}},
                            {
                                "type": "abs",
                                "data": {"axis": "y", "value": round(y * 32767 / 1151)},
                            },
                            {"type": "btn", "data": {"button": "left", "down": down}},
                        ]
                else:
                    raise ValueError("Unsupported front-panel action")
                record = {"action": value}
                for down in (True, False):
                    rsp.send("c")
                    qmp.command("input-send-event", events=event(down))
                    rsp.wait_running(0.001)
                    record["down_us" if down else "released_us"] = wait_us(200000)
                report["actions"].append(record)

            print(json.dumps({"ready": True, "screen": screen("after boot")}), flush=True)
            inputs = (
                iter(json.loads(args.commands.read_text()))
                if args.commands
                else (json.loads(line) for line in sys.stdin)
            )
            for item in inputs:
                report["commands"].append(item)
                for value in item.get("actions", []):
                    action(value)
                if item.get("wait"):
                    rsp.run(item["wait"])
                print(
                    json.dumps({"done": item, "screen": screen(item.get("label", "normal UI"))}),
                    flush=True,
                )
                if item.get("quit"):
                    break
            report["final_registers"] = rsp.registers()
            qmp.command("quit")
            process.wait(timeout=10)
    except Exception as error:
        report["error"] = repr(error)
        report["traceback"] = traceback.format_exc()
        print(report["traceback"], flush=True)
    finally:
        if process and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        if rsp:
            rsp.log.close()
        report["final_nand_sha256"] = digest(nand)
        report["seed_unchanged"] = digest(args.seed) == seed_hash
        save(out / "run.json", report)
    return int("error" in report)


if __name__ == "__main__":
    raise SystemExit(main())
