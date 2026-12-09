# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare exact generated bignum multiplication, powers and remainders to Python."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import subprocess
import tempfile
from pathlib import Path

from check_engine import identity_map, verify

HERE = Path(__file__).resolve().parent


def cases() -> tuple[list[tuple[str, int, int, int]], list[int]]:
    values: list[tuple[str, int, int, int]] = []
    randomizer = random.Random(0x31B16)
    for exponent in (0, 1, 2, 3, 31, 32, 33, 63, 64, 65, 127, 128, 129, 511, 512, 4095):
        edge = (1 << exponent) - 1
        for a, b in ((edge, edge), (-edge, edge), (edge, -edge), (edge, 1), (edge, 0)):
            values.append(("m", a, b, a * b))
    for _ in range(160):
        a = randomizer.getrandbits(randomizer.randrange(1, 4097))
        b = randomizer.getrandbits(randomizer.randrange(1, 4097)) or 1
        a *= randomizer.choice((-1, 1))
        b *= randomizer.choice((-1, 1))
        values.extend((("m", a, b, a * b), ("r", a, b, (abs(a) % abs(b)) * (-1 if a < 0 else 1))))
    for a in (-17, -3, -1, 0, 1, 2, 31, (1 << 127) - 1):
        for exponent in (0, 1, 2, 3, 7, 16, 31, 32, 63):
            values.append(("p", a, exponent, a**exponent))
    for a in (-1, 0, 1):
        values.append(("p", a, 0xFFFFFFFF, a**0xFFFFFFFF))
    fault_indices = list(range(len(values), len(values) + 3))
    a, b = (1 << 4095) - 1, (1 << 2048) + 17
    values.extend((("m", a, b, a * b), ("r", a, b, a % b), ("p", 17, 1023, 17**1023)))
    return values, fault_indices


def oracle_header() -> str:
    lines: list[str] = []
    entries: list[str] = []
    values, faults = cases()
    for index, (operation, a, b, expected) in enumerate(values):
        sizes: list[str] = []
        signs: list[str] = []
        for name, value in (("a", a), ("b", b), ("expected", expected)):
            signs.append("-1" if value < 0 else "1")
            value = abs(value)
            limbs = [
                str((value >> bit) & 0xFFFFFFFF) + "u"
                for bit in range(0, max(1, value.bit_length()), 32)
            ]
            sizes.append(str(len(limbs)))
            lines.append(f"static const unsigned {name}_{index}[] = {{{','.join(limbs)}}};")
        entries.append(
            "{'"
            + operation
            + "',"
            + str(b if operation == "p" else 0)
            + "u,"
            + ",".join([*signs, *sizes, f"a_{index}", f"b_{index}", f"expected_{index}"])
            + "}"
        )
    lines.append("static const bigint_case bigint_cases[] = {" + ",".join(entries) + "};")
    lines.append(
        "static const unsigned bigint_fault_cases[] = {" + ",".join(map(str, faults)) + "};"
    )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    build = args.build.resolve()
    receipt = json.loads((build / "build.json").read_text())
    port = build / "source/eigenmath-port"
    identities = identity_map(receipt["generated_engine_sources"])
    names = ("bignum.cpp", "mmul.cpp", "mpow.cpp", "defs.h", "prototypes.h", "stdafx.h")
    verify(port / "src", {name: identities[name] for name in names})
    with tempfile.TemporaryDirectory(prefix="aspex-bigint-") as temporary:
        output = Path(temporary)
        header = oracle_header()
        (output / "bigint_cases.h").write_text(header)
        binary = output / "bigint"
        command = [
            os.environ.get("CXX", "g++"),
            "-std=c++11",
            "-O1",
            "-g",
            "-fno-strict-aliasing",
            "-ffunction-sections",
            "-fdata-sections",
            "-Wno-write-strings",
            "-fsanitize=address,undefined",
            "-fno-omit-frame-pointer",
            "-no-pie",
            "-DLINUX",
            *["-I" + str(p) for p in (output, HERE, port / "include", port / "src")],
            str(HERE / "bigint_test.cpp"),
            *[str(port / "src" / name) for name in ("bignum.cpp", "mmul.cpp", "mpow.cpp")],
            "-Wl,--gc-sections",
            "-o",
            str(binary),
        ]
        subprocess.run(command, check=True)
        completed = subprocess.run(
            [str(binary)],
            check=True,
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "ASAN_OPTIONS": "detect_leaks=0",
                "UBSAN_OPTIONS": "halt_on_error=1",
            },
        )
        report = {
            "status": "PASS",
            "host_sanitizers": ["address", "undefined"],
            "original_os_execution": False,
            "oracle": "Python integer multiplication, power and truncated-division remainder",
            "oracle_header_sha256": hashlib.sha256(header.encode()).hexdigest(),
            "generated_source_sha256": {name: identities[name] for name in names},
            "metrics": json.loads(completed.stdout),
        }
        if args.out:
            args.out.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report))


if __name__ == "__main__":
    main()
