#!/usr/bin/env python3
"""Boot a copied EmuGII NAND and replay normal front-panel actions.

JSON lines on stdin contain actions such as key:2 or click:apps, a label,
optional wait seconds, and quit. Screens and the exact action log are retained.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from firmware.sb_gate import inspect
from tools.json_data import decode_object, float_value, list_value, object_value, str_value
from tools.model_checkpoint import digest, source_stream, stream_copy
from tools.model_identity import check_model
from tools.model_install import LoggedRSP, dispatch_updater, qemu_host_command, save
from tools.model_protocol import QMP, port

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

    def send(self, body: str) -> None:
        if body.startswith(("M", "X", "P", "G")):
            if self.sealed:
                raise RuntimeError("UI replay does not write guest memory or registers")
            self.last_guest_write = self.seq + 1
        return super().send(body)


def main() -> int:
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
    gate: dict[str, object] = {}
    sections = inspect(args.firmware.read_bytes(), gate)
    seed_hash = digest(args.seed)
    out.mkdir(parents=True, exist_ok=False)
    nand = out / "nand-working.bin"
    with source_stream(args.seed) as source, nand.open("xb") as target:
        size, raw_seed_hash = stream_copy(source, target)
    commands: list[dict[str, object]] = []
    actions: list[dict[str, object]] = []
    screens: list[dict[str, str]] = []
    report: dict[str, object] = {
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
        "commands": commands,
        "actions": actions,
        "screens": screens,
    }
    gp, qp = port(), port()
    command = [
        *qemu_host_command(args.binary.resolve(), args.library_path, report),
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
    process: subprocess.Popen[bytes] | None = None
    rsp: BootRSP | None = None
    qmp: QMP | None = None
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

            active_rsp, active_qmp = rsp, qmp

            def screen(label: str) -> dict[str, str]:
                path = out / f"screen-{len(screens):03}.ppm"
                active_qmp.command("screendump", filename=str(path))
                raw_sha = digest(path)
                with Image.open(path) as captured:
                    captured.save(path.with_suffix(".png"))
                with path.open("rb") as source, gzip.open(str(path) + ".gz", "wb") as target:
                    shutil.copyfileobj(source, target)
                path.unlink()
                record = {
                    "label": label,
                    "png": path.with_suffix(".png").name,
                    "raw_ppm_sha256": raw_sha,
                }
                screens.append(record)
                save(out / "run.json", report)
                return record

            def counter() -> int:
                raw = active_rsp.command("m8001c0c0,4")
                if len(raw) != 8:
                    raise RuntimeError("Virtual microsecond counter is unavailable")
                return int.from_bytes(bytes.fromhex(raw), "little")

            def wait_us(microseconds: int) -> int:
                start = counter()
                deadline = time.monotonic() + 30
                while (counter() - start) & 0xFFFFFFFF < microseconds:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Front-panel wait exceeded host timeout")
                    active_rsp.run(0.025)
                return (counter() - start) & 0xFFFFFFFF

            def action(value: str) -> None:
                kind, name = value.split(":", 1)
                if kind == "key":

                    def event(down: bool) -> list[dict[str, object]]:
                        return [
                            {
                                "type": "key",
                                "data": {"down": down, "key": {"type": "qcode", "data": name}},
                            }
                        ]
                elif kind == "click":
                    x, y = BUTTONS[name]

                    def event(down: bool) -> list[dict[str, object]]:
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
                record: dict[str, object] = {"action": value}
                for down in (True, False):
                    active_rsp.send("c")
                    active_qmp.command("input-send-event", events=event(down))
                    active_rsp.wait_running(0.001)
                    record["down_us" if down else "released_us"] = wait_us(200000)
                actions.append(record)

            print(json.dumps({"ready": True, "screen": screen("after boot")}), flush=True)
            inputs = (
                (
                    object_value(value, "UI command")
                    for value in list_value(json.loads(args.commands.read_text()), "UI commands")
                )
                if args.commands
                else (decode_object(line, "UI command") for line in sys.stdin)
            )
            for item in inputs:
                commands.append(item)
                for value in list_value(item.get("actions", []), "actions"):
                    action(str_value(value, "action"))
                if item.get("wait"):
                    rsp.run(float_value(item["wait"], "wait"))
                print(
                    json.dumps(
                        {
                            "done": item,
                            "screen": screen(str_value(item.get("label", "normal UI"), "label")),
                        }
                    ),
                    flush=True,
                )
                if item.get("quit"):
                    break
            report["final_registers"] = rsp.registers()
            qmp.command("quit")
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
        if process and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        if rsp:
            rsp.close()
        report["final_nand_sha256"] = digest(nand)
        report["seed_unchanged"] = digest(args.seed) == seed_hash
        save(out / "run.json", report)
    return int("error" in report)


if __name__ == "__main__":
    raise SystemExit(main())
