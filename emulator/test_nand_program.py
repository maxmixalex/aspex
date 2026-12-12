#!/usr/bin/env python3
"""Exercise NAND program/erase persistence through GPMI qtest, without firmware."""

from __future__ import annotations

import argparse
import hashlib
import json
import socket
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from emulator.test_device_profiles import BYTE, GPMI, Registers

PAGE_DATA = 2048
PAGE_OOB = 64
PAGE_BYTES = PAGE_DATA + PAGE_OOB
PAGES_PER_BLOCK = 64
PAGES = 65536
PROFILE = "h27u1g8f2b-cs0"


@contextmanager
def session(qemu: Path, nand: Path, out: Path, trace: list[dict[str, str]]) -> Iterator[Registers]:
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
        "-global",
        "stmp3770-gpmi.nand-profile=" + PROFILE,
        "-global",
        "stmp3770-digctl.chip-id=0x37b00002",
        "-drive",
        f"if=none,format=raw,file={nand}",
        "-qtest",
        f"tcp:127.0.0.1:{port},server=on,wait=off",
    ]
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
                registers = Registers(stream, trace)
                registers.write(GPMI, BYTE)
                yield registers
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=10)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)
                out.write_text(
                    json.dumps(
                        {
                            "command": command,
                            "process_exit": process.returncode,
                            "qtest": trace,
                        },
                        indent=2,
                    )
                    + "\n"
                )
            if process.returncode != 0:
                raise RuntimeError(f"qtest exited with {process.returncode}")


def program(registers: Registers, row: int, payload: bytes) -> None:
    if len(payload) != PAGE_BYTES:
        raise ValueError("one complete decoded data/OOB page is required")
    registers.send(b"\x80\0\0" + row.to_bytes(2, "little"), 1)
    # The existing GPMI PIO FIFO accepts these bounded chunks. Data continues
    # within the same program command, followed by one program confirm.
    for start in range(0, len(payload), 64):
        registers.send(payload[start : start + 64], 0)
    registers.send(b"\x10", 1)


def read_backing(nand: Path, row: int, pages: int = 1) -> bytes:
    with nand.open("rb") as stream:
        stream.seek(row * PAGE_BYTES)
        return stream.read(pages * PAGE_BYTES)


def run(qemu: Path, out: Path) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=False)
    nand = out / "synthetic-nand.bin"
    # Sparse, synthetic interleaved storage. Only the two blocks under test
    # need initialized bytes; no user NAND or firmware is accepted as input.
    with nand.open("xb") as stream:
        stream.truncate(PAGES * PAGE_BYTES)
        stream.write(b"\xff" * (2 * PAGES_PER_BLOCK * PAGE_BYTES))
    first = bytes((i * 37 + 0xA5) & 255 for i in range(PAGE_BYTES))
    mask = bytes((i * 13 + 0x3C) & 255 for i in range(PAGE_BYTES))
    combined = bytes(a & b for a, b in zip(first, mask, strict=True))
    neighbor = bytes((i * 11 + 0x5A) & 255 for i in range(PAGE_BYTES))
    fresh = bytes((i * 7 + 0xC3) & 255 for i in range(PAGE_BYTES))
    erased = b"\xff" * PAGE_BYTES
    checks: list[dict[str, object]] = []
    report: dict[str, object] = {
        "schema": "aspex.nand-program-contract.v1",
        "guest_execution": False,
        "physical_ecc_emulation": False,
        "synthetic_nand": True,
        "binary_sha256": hashlib.sha256(qemu.read_bytes()).hexdigest(),
        "checks": checks,
        "passed": False,
    }

    def check(name: str, actual: bytes, expected: bytes) -> None:
        passed = actual == expected
        checks.append(
            {
                "name": name,
                "passed": passed,
                "actual_bytes": len(actual),
                "expected_bytes": len(expected),
                "actual_sha256": hashlib.sha256(actual).hexdigest(),
                "expected_sha256": hashlib.sha256(expected).hexdigest(),
            }
        )
        if not passed:
            raise AssertionError(name)

    try:
        with session(qemu, nand, out / "program.json", []) as reg:
            check("Hynix ID", reg.identify(), bytes.fromhex("adf1001dadf1001dffff"))
            program(reg, 0, first)
            check("fresh program status", reg.status(), b"\xc0")
            check("fresh data and OOB", read_backing(nand, 0), first)
            program(reg, PAGES_PER_BLOCK, neighbor)
            check("neighbor program status", reg.status(), b"\xc0")
            program(reg, 0, erased)
            check("overwrite status", reg.status(), b"\xc0")
            check("program FF cannot restore cleared data bits", reg.page(0), first[:1])
            check(
                "program FF cannot restore cleared data or OOB bits",
                read_backing(nand, 0),
                first,
            )
            program(reg, 0, mask)
            check("further program status", reg.status(), b"\xc0")
            check(
                "program retains the bitwise intersection",
                read_backing(nand, 0),
                combined,
            )
        with session(qemu, nand, out / "erase.json", []) as reg:
            check("reopened data", reg.page(0), combined[:1])
            program(reg, 0, erased)
            check("reopened program status", reg.status(), b"\xc0")
            check(
                "reopened data and OOB retain cleared bits",
                read_backing(nand, 0),
                combined,
            )
            reg.send(b"\x60\0\0", 1)
            reg.send(b"\xd0", 1)
            check("explicit erase status", reg.status(), b"\xc0")
            check("explicit erase restores data", reg.page(0), b"\xff")
            check(
                "explicit erase restores whole block data and OOB",
                read_backing(nand, 0, PAGES_PER_BLOCK),
                erased * PAGES_PER_BLOCK,
            )
            check(
                "erase preserves the next block",
                read_backing(nand, PAGES_PER_BLOCK),
                neighbor,
            )
            program(reg, 0, fresh)
            check("fresh program after erase status", reg.status(), b"\xc0")
            check("fresh program after erase data and OOB", read_backing(nand, 0), fresh)
        with session(qemu, nand, out / "reopen.json", []) as reg:
            check("fresh data survives reopen", reg.page(0), fresh[:1])
            program(reg, 0, erased)
            check("final program status", reg.status(), b"\xc0")
            check("fresh data and OOB survive reopen", read_backing(nand, 0), fresh)
            check(
                "neighbor survives reopen",
                read_backing(nand, PAGES_PER_BLOCK),
                neighbor,
            )
        report["passed"] = True
        return report
    finally:
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.qemu.resolve(strict=True), args.out.resolve())))


if __name__ == "__main__":
    main()
