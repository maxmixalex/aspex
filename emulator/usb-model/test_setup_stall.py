#!/usr/bin/env python3
"""Exercise controller SETUP/stall semantics with qtest, without ARM firmware."""

from __future__ import annotations

import argparse
import hashlib
import json
import socket
import subprocess
import time
from pathlib import Path

USB = 0x80080000
STALL = 0x00010001


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    command = [
        str(args.qemu.resolve()),
        "-M",
        "stmp3770",
        "-accel",
        "qtest",
        "-display",
        "none",
        "-serial",
        "none",
        "-monitor",
        "none",
        "-qtest",
        f"tcp:127.0.0.1:{port},server=on,wait=off",
    ]
    checks: list[dict[str, object]] = []
    trace: list[dict[str, str]] = []
    report: dict[str, object] = {
        "schema": "aspex.usb-setup-contract.v1",
        "guest_execution": False,
        "binary_sha256": hashlib.sha256(args.qemu.read_bytes()).hexdigest(),
        "checks": checks,
        "qtest": trace,
        "passed": False,
    }
    with (args.out / "stderr.log").open("wb") as error:
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=error)
        try:
            deadline = time.monotonic() + 5
            while True:
                try:
                    connection = socket.create_connection(("127.0.0.1", port), timeout=1)
                    break
                except OSError:
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("qtest did not start") from None
                    time.sleep(0.02)
            with connection, connection.makefile("rwb", buffering=0) as stream:

                def q(text: str) -> int:
                    stream.write((text + "\n").encode())
                    response = stream.readline().decode().strip()
                    trace.append({"command": text, "response": response})
                    if not response.startswith("OK"):
                        raise RuntimeError(response)
                    return int(response.split()[1], 16) if response.startswith("OK 0x") else 0

                def write(offset: int, value: int) -> None:
                    q(f"writel {USB + offset:#x} {value:#x}")

                def check(name: str, offset: int, mask: int, expected: int) -> None:
                    actual = q(f"readl {USB + offset:#x}") & mask
                    checks.append({"name": name, "actual": actual, "expected": expected})
                    if actual != expected:
                        raise AssertionError(name)

                def setup(endpoint: int) -> None:
                    write(0x804, 0x01000680)
                    write(0x808, 0x00120000)
                    write(0x800, 0x80000000 | endpoint)

                write(0x1A8, 2)  # Device mode; no guest code or filesystem.
                write(0x158, 0x10000)  # SRAM queue-head storage used by SETUP DMA.
                write(0x1C0, STALL)
                check("both EP0 stalls can be set", 0x1C0, STALL, STALL)
                setup(0)
                check("SETUP clears both EP0 stalls", 0x1C0, STALL, 0)
                check("SETUP status is pending", 0x1AC, 1, 1)
                write(0x1C0, STALL)
                check("pending SETUP suppresses new EP0 stalls", 0x1C0, STALL, 0)
                write(0x1AC, 1)
                write(0x1C0, STALL)
                check("acknowledged SETUP permits stalls", 0x1C0, STALL, STALL)
                write(0x1C4, 0x00880088 | STALL)  # EP1 bulk in both directions.
                setup(1)
                check("SETUP does not clear bulk stalls", 0x1C4, STALL, STALL)
                write(0x1C4, 0x00880088 | STALL)
                check("pending SETUP does not suppress bulk stalls", 0x1C4, STALL, STALL)
                write(0x1AC, 2)
                write(0x1C4, 0x00880080 | STALL)  # RX control, TX bulk.
                setup(1)
                check("only the control direction clears", 0x1C4, STALL, 0x10000)
                write(0x1C4, 0x00880080 | STALL)
                check("only the pending control direction stays clear", 0x1C4, STALL, 0x10000)
                write(0x1AC, 2)
                write(0x1C4, 0x00800088 | STALL)  # RX bulk, TX control.
                setup(1)
                check("TX control clears independently", 0x1C4, STALL, 1)
                report["passed"] = True
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
            (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"passed": report["passed"], "checks": len(checks)}))


if __name__ == "__main__":
    main()
