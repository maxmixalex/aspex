#!/usr/bin/env python3
"""Contract checks for physical inputs only; no ARM firmware is executed."""

import argparse
import hashlib
import json
import socket
import subprocess
import time
from pathlib import Path


def port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--qemu", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    tp, qp = port(), port()
    command = [
        str(a.qemu.resolve()),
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
        f"tcp:127.0.0.1:{tp},server=on,wait=off",
        "-qmp",
        f"tcp:127.0.0.1:{qp},server=on,wait=off",
    ]
    commands: list[dict[str, str]] = []
    checks: list[dict[str, str | int]] = []
    report: dict[str, object] = {
        "guest_execution": False,
        "commands": commands,
        "checks": checks,
        "binary_sha256": hashlib.sha256(a.qemu.read_bytes()).hexdigest(),
    }
    with (a.out / "stderr.log").open("wb") as error:
        proc = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=error)
        try:
            for _ in range(100):
                try:
                    s = socket.create_connection(("127.0.0.1", tp), timeout=1)
                    break
                except OSError as error:
                    if proc.poll() is not None:
                        raise RuntimeError("emulator exited during startup") from error
                    time.sleep(0.02)
            else:
                raise RuntimeError("qtest startup timeout")
            s.settimeout(5)
            stream = s.makefile("rwb", buffering=0)

            def q(text: str) -> int | None:
                stream.write((text + "\n").encode())
                reply = stream.readline().decode().strip()
                commands.append({"command": text, "reply": reply})
                if not reply.startswith("OK"):
                    raise RuntimeError(reply)
                return int(reply.split()[1], 16) if reply.startswith("OK 0x") else None

            def check(name: str, address: int, mask: int, expected: int) -> None:
                read_value = q(f"readl {address:#x}")
                if read_value is None:
                    raise RuntimeError("qtest readl returned no value")
                actual = read_value & mask
                checks.append({"name": name, "actual": actual, "expected": expected})
                if actual != expected:
                    raise AssertionError(name)

            q("writel 0x80044008 0x40000000")
            q("writel 0x80044014 2")
            q("writel 0x80044004 8")
            check("disconnected VBUS", 0x800440B0, 0x12, 0)
            q("set_irq_in /machine/soc/power vbus-present 0 1")
            check("valid external 5V status", 0x800440B0, 0x3C01F, 0x3801E)
            check("insertion flag", 0x80044000, 0x10, 0x10)
            check("insertion IRQ is ICOLL3", 0x80000040, 8, 8)
            q("writel 0x80044008 0x10")
            check("IRQ acknowledgement does not relatch same level", 0x80000040, 8, 0)
            q("writel 0x80044008 0x20")
            q("set_irq_in /machine/soc/power vbus-present 0 0")
            check("removal flag", 0x80044000, 0x10, 0x10)
            check("removal IRQ is ICOLL3", 0x80000040, 8, 8)
            q("writel 0x80044008 0x18")
            check("disabled acknowledged VBUS IRQ", 0x80000040, 8, 0)
            q("writel 0x80018008 0xc0000000")
            q("set_irq_in /machine/soc/pinctrl pin 60 1")
            check("external GPIO60 high", 0x80018510, 0x10000000, 0x10000000)
            q("writel 0x80018614 0x10000000")
            check("guest output takes precedence", 0x80018510, 0x10000000, 0)
            q("writel 0x80018618 0x10000000")
            check("guest input restores physical pad", 0x80018510, 0x10000000, 0x10000000)
            q("writel 0x80018714 0x10000000")
            q("writel 0x80018814 0x10000000")
            q("writel 0x80018a14 0x10000000")
            q("set_irq_in /machine/soc/pinctrl pin 60 0")
            q("set_irq_in /machine/soc/pinctrl pin 60 1")
            check(
                "physical GPIO edge uses existing interrupt logic",
                0x80018B10,
                0x10000000,
                0x10000000,
            )
            report["passed"] = True
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
            (a.out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"passed": report["passed"], "checks": len(checks)}))


if __name__ == "__main__":
    main()
