#!/usr/bin/env python3
"""Check explicit chip/NAND profiles with qtest; no firmware or NAND file is used."""

from __future__ import annotations

import argparse
import hashlib
import json
import socket
import subprocess
import time
from pathlib import Path

GPMI = 0x8000C000
CHIPID = 0x8001C310
RUN = 1 << 29
BYTE = 1 << 23


class Registers:
    def __init__(self, stream: socket.SocketIO, trace: list[dict[str, str]]) -> None:
        self.stream = stream
        self.trace = trace

    def command(self, command: str) -> int:
        self.stream.write((command + "\n").encode())
        while True:
            response = self.stream.readline().decode().strip()
            if not response.startswith("IRQ "):
                break
        self.trace.append({"command": command, "response": response})
        if not response.startswith("OK"):
            raise RuntimeError(response)
        return int(response.split()[1], 16) if response.startswith("OK 0x") else 0

    def write(self, address: int, value: int) -> None:
        self.command(f"writel {address:#x} {value:#x}")

    def read(self, address: int) -> int:
        return self.command(f"readl {address:#x}")

    def send(self, data: bytes, address: int, cs: int = 0) -> None:
        for value in data:
            self.command(f"writeb {GPMI + 0xA0:#x} {value:#x}")
        self.write(GPMI, RUN | BYTE | (cs << 20) | (address << 17) | (1 << 16) | len(data))

    def receive(self, count: int, cs: int = 0) -> bytes:
        self.write(GPMI, RUN | BYTE | (1 << 24) | (cs << 20) | count)
        return bytes(self.command(f"readb {GPMI + 0xA0:#x}") for _ in range(count))

    def identify(self, cs: int = 0) -> bytes:
        self.send(b"\x90\0", 1, cs)
        return self.receive(10, cs)

    def status(self, cs: int = 0) -> bytes:
        self.send(b"\x70", 1, cs)
        return self.receive(1, cs)

    def program(self, row: int, value: int, cs: int = 0) -> None:
        self.send(b"\x80\0\0" + row.to_bytes(2, "little"), 1, cs)
        self.send(bytes([value]), 0, cs)
        self.send(b"\x10", 1, cs)

    def page(self, row: int) -> bytes:
        self.send(b"\0\0\0" + row.to_bytes(2, "little"), 1)
        self.send(b"\x30", 1)
        return self.receive(1)


def run(qemu: Path, out: Path, profile: str | None, chip: int | None) -> int:
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    command = [
        str(qemu),
        "-M",
        "stmp3770",
        "-accel",
        "qtest",
        "-display",
        "none",
        "-monitor",
        "none",
        "-serial",
        "none",
        "-qtest",
        f"tcp:127.0.0.1:{port},server=on,wait=off",
    ]
    if profile is not None:
        command += ["-global", "stmp3770-gpmi.nand-profile=" + profile]
    if chip is not None:
        command += ["-global", f"stmp3770-digctl.chip-id={chip:#x}"]
    trace: list[dict[str, str]] = []
    checks: list[dict[str, object]] = []
    report: dict[str, object] = {
        "command": command,
        "qtest": trace,
        "checks": checks,
        "passed": False,
    }

    def check(name: str, actual: bytes | int, expected: bytes | int) -> None:
        checks.append(
            {
                "name": name,
                "actual": actual.hex() if isinstance(actual, bytes) else actual,
                "expected": expected.hex() if isinstance(expected, bytes) else expected,
            }
        )
        if actual != expected:
            raise AssertionError(name)

    with out.with_suffix(".stderr.log").open("wb") as error:
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=error)
        try:
            deadline = time.monotonic() + 10
            while True:
                try:
                    connection = socket.create_connection(("127.0.0.1", port), timeout=1)
                    break
                except OSError:
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("qtest did not start") from None
                    time.sleep(0.02)
            connection.settimeout(5)
            with connection, connection.makefile("rwb", buffering=0) as stream:
                reg = Registers(stream, trace)
                expected_chip = 0x37B00000 if chip is None else chip
                check("chip ID", reg.read(CHIPID), expected_chip)
                reg.write(CHIPID, 0xFFFFFFFF)
                check("chip ID remains guest read-only", reg.read(CHIPID), expected_chip)
                reg.write(0x800400F0, 2)
                reg.command("clock_step 1000000")
                check("configured chip ID survives chip reset", reg.read(CHIPID), expected_chip)
                reg.write(GPMI, BYTE)
                ids = {
                    None: bytes.fromhex("ecdc109554ffffffffff"),
                    "legacy": bytes.fromhex("ecdc109554ffffffffff"),
                    "k9f1g08u0d-cs0": bytes.fromhex("ecf1009540ffffffffff"),
                    "h27u1g8f2b-cs0": bytes.fromhex("adf1001dadf1001dffff"),
                }
                check("READ ID", reg.identify(), ids[profile])
                single = profile in ("k9f1g08u0d-cs0", "h27u1g8f2b-cs0")
                check("status", reg.status(), b"\xc0" if single else b"\xe0")
                for cs in range(1, 4):
                    check(f"CE{cs} ID", reg.identify(cs), b"\xff" * 10 if single else ids[profile])
                    check(f"CE{cs} status", reg.status(cs), b"\xff" if single else b"\xe0")
                if single:
                    # All writes below affect only this process's initially erased RAM-backed NAND.
                    for row, value in ((0, 0x11), (63, 0x22), (64, 0x33), (65535, 0x44)):
                        reg.program(row, value)
                        check(f"program row {row} status", reg.status(), b"\xc0")
                        check(
                            f"two-column/two-row cycles at row {row}", reg.page(row), bytes([value])
                        )
                    reg.program(64, 0x66, cs=1)
                    check("absent CE cannot mutate CE0", reg.page(64), b"\x33")
                    reg.send(b"\x60\x3f\0", 1)  # Two erase row cycles select block zero.
                    reg.send(b"\xd0", 1)
                    check("erase status", reg.status(), b"\xc0")
                    check("erase covers first page", reg.page(0), b"\xff")
                    check("erase covers page 63", reg.page(63), b"\xff")
                    check("64-page erase leaves next block", reg.page(64), b"\x33")
                    check("last of 65536 pages stays independent", reg.page(65535), b"\x44")
                report["passed"] = True
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
            report["process_exit"] = process.returncode
            out.write_text(json.dumps(report, indent=2) + "\n")
    return len(checks)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    qemu = args.qemu.resolve(strict=True)
    args.out.mkdir(parents=True, exist_ok=False)
    profiles = [None, "legacy", "k9f1g08u0d-cs0", "h27u1g8f2b-cs0"]
    reports = [run(qemu, args.out / f"profile-{i}.json", p, None) for i, p in enumerate(profiles)]
    # A synthetic override exercises configuration, without asserting a physical CHIPID.
    reports.append(run(qemu, args.out / "override.json", "h27u1g8f2b-cs0", 0x37B00001))
    invalid = subprocess.run(
        [
            str(qemu),
            "-M",
            "stmp3770",
            "-display",
            "none",
            "-global",
            "stmp3770-gpmi.nand-profile=unknown",
        ],
        capture_output=True,
        timeout=10,
        check=False,
    )
    (args.out / "invalid-profile.stderr.log").write_bytes(invalid.stderr)
    if invalid.returncode == 0 or b"unknown NAND profile" not in invalid.stderr:
        raise AssertionError("unknown profile must be rejected before starting")
    with qemu.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    report = {
        "schema": "aspex.device-profile-contract.v1",
        "guest_execution": False,
        "persistent_nand": False,
        "physical_identity_acceptance": False,
        "binary_sha256": digest,
        "profiles": len(reports),
        "checks": sum(reports),
        "unknown_profile_exit": invalid.returncode,
        "passed": True,
    }
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
