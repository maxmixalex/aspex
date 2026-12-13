#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare exact binary64 formatting against the host C implementation."""

import ctypes
import json
import random
import struct
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory(prefix="eigen-format-") as temporary:
    library = Path(temporary) / "format.so"
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fPIC",
            "-shared",
            str(ROOT / "format.c"),
            "-o",
            str(library),
        ],
        check=True,
    )
    native = ctypes.CDLL(str(library))
    convert = native.eigen_format_double
    convert.argtypes = (ctypes.c_char_p, ctypes.c_size_t, ctypes.c_double, ctypes.c_uint)
    convert.restype = ctypes.c_int
    libc = ctypes.CDLL(None)
    reference = libc.snprintf
    reference.argtypes = (ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p)
    rng = random.Random(830619)
    bits = [
        0,
        1,
        2,
        (1 << 52) - 1,
        1 << 52,
        0x7FEFFFFFFFFFFFFF,
        0x8000000000000000,
        0x7FF0000000000000,
        0xFFF0000000000000,
        0x7FF8000000000001,
    ]
    values = [struct.unpack("<d", struct.pack("<Q", value))[0] for value in bits]
    values += [1.0, -1.0, 2.5, 3.5, 1e-4, 1e-5, 1e10, 1.2345678901234567]
    values += [struct.unpack("<d", rng.randbytes(8))[0] for _ in range(12000)]
    actual = ctypes.create_string_buffer(128)
    expected = ctypes.create_string_buffer(128)
    checks = 0
    for value in values:
        for precision in (1, 6, 10, 17):
            got = convert(actual, len(actual), value, precision)
            wanted = reference(
                expected, len(expected), f"%.{precision}g".encode(), ctypes.c_double(value)
            )
            assert (got, actual.value) == (wanted, expected.value), (
                value.hex(),
                precision,
                actual.value,
                expected.value,
            )
            checks += 1
    for capacity in range(32):
        actual.raw = b"Z" * len(actual)
        length = convert(actual, capacity, 1.2345678901234567e-120, 17)
        reference(expected, len(expected), b"%.17g", ctypes.c_double(1.2345678901234567e-120))
        assert length == len(expected.value)
        if capacity:
            assert actual.value == expected.value[: capacity - 1]
        assert actual.raw[capacity:] == b"Z" * (len(actual) - capacity)
        checks += 1
    assert convert(None, 0, 1.25, 17) == 4
    assert convert(actual, len(actual), 1.25, 18) == -1
    print(
        json.dumps(
            {
                "status": "PASS",
                "binary64_comparisons": checks - 32,
                "truncation_guards": 32,
                "guest_executed": False,
            }
        )
    )
