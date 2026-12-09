#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent exact-spectrum/Sturm and Decimal certificates, host and ARM leaf."""

from __future__ import annotations

import argparse
import ctypes as ct
import hashlib
import itertools
import json
import math
import os
import struct
import subprocess
import sys
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path
from typing import Any

from check_phase import create_arm_machine
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
    UC_ARM_REG_SP,
    UC_CPU_ARM_926,
)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.axrt import pack, parse

POLL = ct.CFUNCTYPE(ct.c_int32, ct.c_void_p)


class Request(ct.Structure):
    _fields_ = [
        *[
            (name, ct.c_uint32)
            for name in ("version", "bytes", "order", "capacity", "sweeps_max", "flags")
        ],
        ("input", ct.POINTER(ct.c_double)),
        ("work", ct.POINTER(ct.c_double)),
        ("poll", POLL),
        ("context", ct.c_void_p),
        *[(name, ct.c_uint32) for name in ("sweeps", "rotations", "polls")],
        *[
            (name, ct.c_double)
            for name in ("scale", "norm", "residual", "orthogonality", "tolerance")
        ],
    ]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def characteristic(a: list[list[Fraction]]) -> list[Fraction]:
    """Exact Faddeev-LeVerrier characteristic polynomial, no Jacobi iteration."""
    n = len(a)
    b = [[Fraction(i == j) for j in range(n)] for i in range(n)]
    coefficients = [Fraction(1)]
    for k in range(1, n + 1):
        b = [
            [sum((a[i][t] * b[t][j] for t in range(n)), Fraction(0)) for j in range(n)]
            for i in range(n)
        ]
        coefficient = -sum((b[i][i] for i in range(n)), Fraction(0)) / k
        coefficients.append(coefficient)
        for i in range(n):
            b[i][i] += coefficient
    return coefficients


def remainder(a: list[Fraction], b: list[Fraction]) -> list[Fraction]:
    result = a[:]
    while len(result) >= len(b):
        factor = result[0] / b[0]
        result = [v - factor * b[i] if i < len(b) else v for i, v in enumerate(result)][1:]
        while result and not result[0]:
            result.pop(0)
    return result


def sturm_roots(a: list[list[Fraction]]) -> list[float]:
    """Isolate every simple real root in rational intervals narrower than 2^-150."""
    polynomial = characteristic(a)
    n = len(a)
    sequence = [polynomial, [v * (n - i) for i, v in enumerate(polynomial[:-1])]]
    while sequence[-1]:
        tail = [-v for v in remainder(sequence[-2], sequence[-1])]
        if not tail:
            break
        # Positive normalization prevents irrelevant coefficient growth.
        sequence.append([v / abs(tail[0]) for v in tail])

    def variations(x: Fraction) -> int:
        signs = []
        for p in sequence:
            value = Fraction(0)
            for coefficient in p:
                value = value * x + coefficient
            if value:
                signs.append(value > 0)
        return sum(left != right for left, right in itertools.pairwise(signs))

    bound = max(sum(map(abs, row), Fraction(0)) for row in a) + 1
    initial = variations(-bound)
    if initial - variations(bound) != n:
        raise ValueError("Sturm fixture requires a simple spectrum")
    roots = []
    for index in range(n):
        low, high = -bound, bound
        for _ in range(180):
            middle = (low + high) / 2
            if initial - variations(middle) > index:
                high = middle
            else:
                low = middle
        roots.append(float((low + high) / 2))
    return roots


def spectrum_matrix(values: list[Fraction]) -> list[list[float]]:
    """A=H diag(values) H^T, H a rational orthogonal Householder matrix."""
    n = len(values)
    v = [Fraction((i % 5) + 1) for i in range(n)]
    s = sum((x * x for x in v), Fraction(0))
    weighted = sum((v[i] ** 2 * values[i] for i in range(n)), Fraction(0))
    return [
        [
            float(
                (values[i] if i == j else 0)
                + v[i] * v[j] * (4 * weighted / s**2 - 2 * (values[i] + values[j]) / s)
            )
            for j in range(n)
        ]
        for i in range(n)
    ]


def certificates(a: list[list[float]], values: list[float], q: list[float]) -> tuple[float, float]:
    n = len(a)
    with localcontext() as context:
        context.prec = 90
        scale = max(Decimal.from_float(abs(v)) for row in a for v in row)
        if not scale:
            scale = Decimal(1)
        original = [[Decimal.from_float(v) / scale for v in row] for row in a]
        vectors = [[Decimal.from_float(v) for v in q[i * n : (i + 1) * n]] for i in range(n)]
        eigenvalues = [Decimal.from_float(v) / scale for v in values]
        residual, orthogonal = Decimal(0), Decimal(0)
        norm = sum((v * v for row in original for v in row), Decimal(0)).sqrt()
        for i in range(n):
            for j in range(n):
                error = (
                    sum(original[i][k] * vectors[j][k] for k in range(n))
                    - eigenvalues[j] * vectors[j][i]
                )
                residual += error * error
                error = sum((vectors[i][k] * vectors[j][k] for k in range(n)), Decimal(0)) - (
                    i == j
                )
                orthogonal += error * error
        return float(residual.sqrt() / norm) if norm else 0, float(orthogonal.sqrt())


def cases() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for n in (1, 2, 3, 4, 8, 12, 24, 36, 45):
        values = [Fraction(i - n // 2, 4) for i in range(n)]
        result.append(
            {
                "name": f"rational-spectrum-{n}",
                "matrix": spectrum_matrix(values),
                "oracle": list(map(float, values)),
                "status": 0,
            }
        )
    for name, values in (
        (
            "repeated",
            [Fraction(-2), Fraction(-2), Fraction(0), Fraction(0), Fraction(3), Fraction(3)],
        ),
        ("clustered", [Fraction(1) + Fraction(i, 2**40) for i in range(6)]),
    ):
        result.append(
            {
                "name": name,
                "matrix": spectrum_matrix(values),
                "oracle": list(map(float, values)),
                "status": 0,
            }
        )
    for n in (3, 5, 7):
        rational = [
            [
                Fraction(((i + j) * 13 + i * j * 7) % 31 - 15, 8)
                + (Fraction(i, 16) if i == j else 0)
                for j in range(n)
            ]
            for i in range(n)
        ]
        result.append(
            {
                "name": f"sturm-{n}",
                "matrix": [list(map(float, row)) for row in rational],
                "oracle": sturm_roots(rational),
                "status": 0,
            }
        )
    for name, scale in (("huge", 1e300), ("tiny-normal", 1e-300)):
        values = [Fraction(-2), Fraction(1), Fraction(3)]
        result.append(
            {
                "name": name,
                "matrix": [[x * scale for x in row] for row in spectrum_matrix(values)],
                "oracle": [float(v) * scale for v in values],
                "status": 0,
            }
        )
    result.extend(
        [
            {
                "name": "zero",
                "matrix": [[0.0] * 3 for _ in range(3)],
                "oracle": [0.0] * 3,
                "status": 0,
            },
            {
                "name": "signed-zero",
                "matrix": [[1.0, -0.0], [0.0, 2.0]],
                "oracle": [1.0, 2.0],
                "status": 0,
            },
            {
                "name": "subnormal-diagonal",
                "matrix": [[5e-324, 0.0], [0.0, 1e-323]],
                "oracle": [5e-324, 1e-323],
                "status": 0,
            },
            {
                "name": "asymmetry-one-ulp",
                "matrix": [[1.0, 1.0], [math.nextafter(1, 2), 2.0]],
                "status": 4,
            },
            {"name": "asymmetry-small", "matrix": [[1.0, 1e-100], [0.0, 2.0]], "status": 4},
            {"name": "nonfinite-nan", "matrix": [[1.0, math.nan], [math.nan, 2.0]], "status": 3},
            {"name": "nonfinite-inf", "matrix": [[math.inf, 0.0], [0.0, 1.0]], "status": 3},
            {
                "name": "range-overflow",
                "matrix": [[sys.float_info.max] * 2 for _ in range(2)],
                "status": 7,
            },
            {
                "name": "subnormal-accuracy",
                "matrix": [[5e-324, 5e-324], [5e-324, 0.0]],
                "status": 6,
            },
            {
                "name": "sweep-limit",
                "matrix": spectrum_matrix([Fraction(i) for i in range(5)]),
                "status": 5,
                "sweeps": 1,
            },
            {"name": "cancel-entry", "matrix": [[1.0]], "status": 8, "cancel": 1},
            {
                "name": "cancel-rotation",
                "matrix": spectrum_matrix([Fraction(i) for i in range(4)]),
                "status": 8,
                "cancel": 8,
            },
            {
                "name": "work-limit",
                "matrix": spectrum_matrix([Fraction(i) for i in range(4)]),
                "status": 9,
                "cancel": 8,
                "cancel_status": 9,
            },
        ]
    )
    return result


def verify(case: dict[str, Any], row: dict[str, Any]) -> None:
    if row["status"] != case["status"]:
        raise ValueError((case["name"], case["status"], row))
    if row["status"]:
        return
    a, values, q = case["matrix"], row["values"], row["vectors"]
    n = len(a)
    scale = max(abs(v) for r in a for v in r)
    error_bound = scale * 64 * n * sys.float_info.epsilon
    if values != sorted(values) or any(
        abs(v - expected) > error_bound for v, expected in zip(values, case["oracle"], strict=True)
    ):
        raise ValueError((case["name"], "independent eigenvalues", values, case["oracle"]))
    residual, orthogonal = certificates(a, values, q)
    if residual > 1.05 * row["tolerance"] or orthogonal > 1.05 * row["tolerance"]:
        raise ValueError((case["name"], "independent certificates", residual, orthogonal, row))
    row["oracle_residual"], row["oracle_orthogonality"] = residual, orthogonal


def host_case(library: Any, case: dict[str, Any]) -> dict[str, Any]:
    n = len(case["matrix"])
    raw = [v for row in case["matrix"] for v in row]
    original = (ct.c_double * len(raw))(*raw)
    before = bytes(original)
    work = (ct.c_double * (2 * n * n + n))()
    calls = 0

    def poll(_: Any) -> int:
        nonlocal calls
        calls += 1
        return (
            int(case.get("cancel_status", 8))
            if case.get("cancel") and calls >= case["cancel"]
            else 0
        )

    request = Request(
        1, ct.sizeof(Request), n, len(work), case.get("sweeps", 64), 0, original, work, POLL(poll)
    )
    status = library.cas_eigensym_entry(ct.byref(request))
    if bytes(original) != before or calls != request.polls:
        raise ValueError("Input mutated or callback count differs")
    return {
        "name": case["name"],
        "status": status,
        "sweeps": request.sweeps,
        "rotations": request.rotations,
        "polls": request.polls,
        "tolerance": request.tolerance,
        "residual": request.residual,
        "orthogonality": request.orthogonality,
        "values": list(work)[2 * n * n :] if not status else [],
        "vectors": list(work)[n * n : 2 * n * n] if not status else [],
    }


def arm_case(module: Path, callback_elf: Path, case: dict[str, Any], budget: int) -> dict[str, Any]:
    n = len(case["matrix"])
    needed = (3 * n * n + n) * 8 + 16
    capacity = max(0, min(2 * n * n + n, (budget - 16) // 8 - n * n))
    machine = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    payload = module.read_bytes()
    metadata = parse(payload)
    code = 0x10000
    image_bytes, bss_bytes = metadata["image_bytes"], metadata["bss_bytes"]
    image = bytearray(payload[64 : 64 + image_bytes])
    for site in struct.unpack_from(f"<{metadata['reloc_count']}I", payload, 64 + image_bytes):
        struct.pack_into("<I", image, site, struct.unpack_from("<I", image, site)[0] + code)
    machine.mem_map(code, (image_bytes + bss_bytes + 4095) & ~4095)
    machine.mem_write(code, bytes(image))
    with callback_elf.open("rb") as stream:
        elf = ELFFile(stream)
        segments = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        start = min(int(s["p_vaddr"]) for s in segments) & ~4095
        end = max(int(s["p_vaddr"]) + int(s["p_memsz"]) for s in segments)
        machine.mem_map(start, (end - start + 4095) & ~4095)
        for segment in segments:
            machine.mem_write(int(segment["p_vaddr"]), bytes(segment.data()))
        symbols = elf.get_section_by_name(".symtab")
        assert isinstance(symbols, SymbolTableSection)
        matches = symbols.get_symbol_by_name("cas_eigensym_contract_poll")
        assert matches
        callback = matches[0]["st_value"]
    data, stack, stop = 0x2000000, 0x3000000, 0x4000000
    machine.mem_map(data, 0x20000)
    machine.mem_write(data, bytes([0xA5]) * 0x20000)
    machine.mem_map(stack, 16384)
    machine.mem_write(stack, bytes([0xA5]) * 16384)
    machine.mem_map(stop, 4096)
    original = data + 4096
    work = original + n * n * 8
    raw = struct.pack(f"<{n * n}d", *(v for row in case["matrix"] for v in row))
    machine.mem_write(original, raw)
    request = struct.pack(
        "<6I4I3I4x5d",
        1,
        96,
        n,
        capacity,
        case.get("sweeps", 64),
        0,
        original,
        work,
        callback,
        data + 128,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
    )
    machine.mem_write(data, request)
    machine.mem_write(
        data + 128, struct.pack("<3I", 0, case.get("cancel", 0), case.get("cancel_status", 8))
    )
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    machine.reg_write(UC_ARM_REG_SP, stack + 16384)
    machine.reg_write(UC_ARM_REG_LR, stop)
    machine.reg_write(UC_ARM_REG_R0, data)
    saved = (
        UC_ARM_REG_R4,
        UC_ARM_REG_R5,
        UC_ARM_REG_R6,
        UC_ARM_REG_R7,
        UC_ARM_REG_R8,
        UC_ARM_REG_R9,
        UC_ARM_REG_R10,
        UC_ARM_REG_R11,
    )
    for index, register in enumerate(saved):
        machine.reg_write(register, 0x12340000 + index)
    machine.emu_start(code + metadata["entry_offset"], stop, count=400_000_000)
    if machine.reg_read(UC_ARM_REG_PC) != stop or machine.reg_read(UC_ARM_REG_SP) != stack + 16384:
        raise ValueError((case["name"], "ARM did not return"))
    if any(
        machine.reg_read(register) != 0x12340000 + index for index, register in enumerate(saved)
    ):
        raise ValueError("Callee-saved register changed")
    if bytes(machine.mem_read(original, len(raw))) != raw:
        raise ValueError("ARM input changed")
    end = work + capacity * 8
    if bytes(machine.mem_read(end, 16)) != bytes([0xA5]) * 16:
        raise ValueError("ARM workspace overrun")
    status = int(machine.reg_read(UC_ARM_REG_R0))
    fields = struct.unpack("<6I4I3I4x5d", machine.mem_read(data, 96))
    values = (
        list(struct.unpack(f"<{2 * n * n + n}d", machine.mem_read(work, (2 * n * n + n) * 8)))
        if not status
        else []
    )
    stack_data = bytes(machine.mem_read(stack, 16384))
    first_written = next(
        (i for i, value in enumerate(stack_data) if value != 0xA5), len(stack_data)
    )
    return {
        "name": case["name"],
        "status": status,
        "budget": budget,
        "caller_buffer_charge": needed if needed <= budget else 0,
        "required_charge": needed,
        "stack_bytes": 16384 - first_written,
        "sweeps": fields[10],
        "rotations": fields[11],
        "polls": fields[12],
        "residual": fields[15],
        "orthogonality": fields[16],
        "tolerance": fields[17],
        "values": values[2 * n * n :],
        "vectors": values[n * n : 2 * n * n],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--sysroot",
        type=Path,
        default=Path(os.environ.get("ARM_SYSROOT", ROOT / "toolchain/sysroot/usr")),
    )
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    commands: list[list[str]] = []

    def run(command: list[Any], **options: Any) -> None:
        argv = list(map(str, command))
        commands.append(argv)
        subprocess.run(argv, check=True, **options)

    common = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-I" + str(HERE)]
    run(
        [
            "cc",
            *common,
            "-O2",
            "-fPIC",
            "-shared",
            HERE / "eigensym.c",
            "-lm",
            "-o",
            out / "eigensym.so",
        ]
    )
    run(
        [
            "cc",
            *common,
            "-O1",
            "-g",
            "-fsanitize=address,undefined",
            HERE / "eigensym.c",
            HERE / "eigensym_contract.c",
            "-lm",
            "-o",
            out / "contracts",
        ]
    )
    run([out / "contracts"], env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})
    library = ct.CDLL(str(out / "eigensym.so"))
    library.cas_eigensym_entry.argtypes = [ct.POINTER(Request)]
    library.cas_eigensym_entry.restype = ct.c_int32
    fixtures = cases()
    host = []
    for case in fixtures:
        row = host_case(library, case)
        verify(case, row)
        host.append(row)
    print(f"Independent host numerical oracles: {len(host)} passed", flush=True)
    prefix = args.sysroot.resolve() / "bin/arm-none-eabi-"
    compiler = str(prefix) + "gcc"
    flags = [
        "-mcpu=arm926ej-s",
        "-mthumb",
        "-mfloat-abi=soft",
        "-Oz",
        "-flto=1",
        "-ffunction-sections",
        "-fdata-sections",
        "-fno-pic",
        "-fno-pie",
        "-fno-unwind-tables",
        "-ffreestanding",
        "-fno-builtin",
        "-isystem",
        str(args.sysroot / "include/newlib"),
    ]
    wrapper = HERE / "eigensym_module.c"
    run([compiler, *common, *flags, "-c", HERE / "eigensym.c", "-o", out / "eigensym.o"])
    run([compiler, *common, *flags, "-marm", "-fno-lto", "-c", wrapper, "-o", out / "entry.o"])
    link = [
        compiler,
        *flags[:5],
        "-nostdlib",
        "-Wl,--emit-relocs,--build-id=none,--no-undefined,--gc-sections,--target1-abs,-z,max-page-size=4",
        "-Wl,-T," + str(ROOT / "sdk/overlay.ld"),
        out / "entry.o",
        out / "eigensym.o",
        "-L" + str(args.sysroot / "lib/arm-none-eabi/newlib/thumb/nofp"),
        "-Wl,--start-group",
        "-lm",
        "-lc",
        "-lgcc",
        "-Wl,--end-group",
        "-o",
        out / "eigensym.elf",
    ]
    run(link)
    metadata = pack(
        out / "eigensym.elf", out / "eigensym.axrt", 0x30101, instruction_set="arm-thumb-v5tej"
    )
    run(
        [
            compiler,
            *common,
            *flags,
            "-DCAS_ES_ARM_FIXTURE",
            "-nostdlib",
            "-Wl,--build-id=none,--entry=cas_eigensym_contract_poll,-Ttext=0x1000000",
            HERE / "eigensym_contract.c",
            "-o",
            out / "callback.elf",
        ]
    )
    arm = []
    for case in fixtures:
        budgets: tuple[int, ...]
        if len(case["matrix"]) == 36:
            budgets = (32768,)
        elif len(case["matrix"]) == 45 or case["name"] in (
            "rational-spectrum-24",
            "cancel-rotation",
        ):
            budgets = (32768, 49152)
        else:
            budgets = (32768,)
        for budget in budgets:
            row = arm_case(out / "eigensym.axrt", out / "callback.elf", case, budget)
            verify(case if row["required_charge"] <= budget else dict(case, status=2), row)
            arm.append(row)
            print(f"ARM leaf: {case['name']} / {budget} = {row['status']}", flush=True)
    sources = {
        name: sha(HERE / name)
        for name in (
            "eigensym_api.h",
            "eigensym.c",
            "eigensym_module.c",
            "eigensym_contract.c",
            "check_eigensym.py",
        )
    }
    receipt = {
        "schema": "aspex.eigensym-leaf-tests.v1",
        "sources": sources,
        "commands": commands,
        "module": metadata,
        "elf_sha256": sha(out / "eigensym.elf"),
        "host": host,
        "arm": arm,
        "limitation": "Actual relocated ARM numeric leaf; caller buffer quotas only. No Eigen arena, supervisor load/unload or original-OS physical-page acceptance yet. ARM execution time is not Guest time.",
    }
    (out / "report.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(
        json.dumps(
            {
                "host_cases": len(host),
                "arm_cases": len(arm),
                "image_bytes": metadata["image_bytes"],
                "bss_bytes": metadata["bss_bytes"],
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
