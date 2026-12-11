"""Native read-only sampling of the same Unicorn ARM block events."""

from __future__ import annotations

import ctypes
import os
import subprocess
import tempfile
from pathlib import Path

import unicorn
from unicorn import UC_HOOK_BLOCK
from unicorn.unicorn_py3.unicorn import uclib


class _Record(ctypes.Structure):
    basic_blocks: int
    stack_observed_bytes: int
    returned: int
    _fields_ = [
        ("basic_blocks", ctypes.c_uint64),
        ("stack_observed_bytes", ctypes.c_int64),
        ("returned", ctypes.c_uint32),
    ]


class _State(ctypes.Structure):
    blocks: int
    min_sp: int
    count: int
    error: int
    _fields_ = [
        ("blocks", ctypes.c_uint64),
        ("start_block", ctypes.c_uint64),
        *[
            (n, ctypes.c_uint32)
            for n in (
                "min_sp",
                "phase_min_sp",
                "initial_sp",
                "entry_pc",
                "return_pc",
                "active",
                "count",
                "capacity",
            )
        ],
        ("error", ctypes.c_int32),
        ("read", ctypes.c_void_p),
        ("stop", ctypes.c_void_p),
    ]


class NativePhaseSampler:
    """Own one C callback, its Unicorn handle and bounded result buffer."""

    def __init__(self, machine: object, initial_sp: int, entry: int, capacity: int) -> None:
        handle = getattr(machine, "_uch", None)
        if not isinstance(handle, ctypes.c_void_p) or not handle.value or capacity <= 0:
            raise ValueError("Unicorn C handle or sampler capacity differs")
        self.machine = machine
        self.handle = handle
        self.temporary = tempfile.TemporaryDirectory(prefix="aspex-phase-sampler-")
        target = Path(self.temporary.name) / "phase-sampler.so"
        source = Path(__file__).with_name("phase_sampler.c")
        include = Path(unicorn.__file__).parent / "include"
        subprocess.run(
            [
                os.environ.get("CC", "cc"),
                "-std=c11",
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-shared",
                "-fPIC",
                "-I" + str(include),
                str(source),
                "-o",
                str(target),
            ],
            check=True,
        )
        self.library = ctypes.CDLL(str(target))
        self.library.cas_phase_sampler_bytes.argtypes = [ctypes.c_uint32]
        self.library.cas_phase_sampler_bytes.restype = ctypes.c_size_t
        size = int(self.library.cas_phase_sampler_bytes(capacity))
        if size != ctypes.sizeof(_State) + capacity * ctypes.sizeof(_Record):
            raise ValueError("Host sampler C/ctypes layout differs")
        self.buffer = ctypes.create_string_buffer(size)
        self.state = _State.from_buffer(self.buffer)
        self.records = (_Record * capacity).from_buffer(self.buffer, ctypes.sizeof(_State))
        self.capacity = capacity
        self.library.cas_phase_sampler_init.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        self.library.cas_phase_sampler_init.restype = None
        self.library.cas_phase_sampler_init(
            self.buffer,
            initial_sp,
            entry,
            capacity,
            ctypes.cast(uclib.uc_reg_read, ctypes.c_void_p),
            ctypes.cast(uclib.uc_emu_stop, ctypes.c_void_p),
        )
        self.hook = ctypes.c_size_t()
        status = int(
            uclib.uc_hook_add(
                handle,
                ctypes.byref(self.hook),
                UC_HOOK_BLOCK,
                ctypes.cast(self.library.cas_phase_sampler_block, ctypes.c_void_p),
                ctypes.cast(self.buffer, ctypes.c_void_p),
                1,
                0,
            )
        )
        if status:
            raise RuntimeError(f"Unicorn hook operation failed: {status}")

    def snapshot(self) -> tuple[dict[str, int], list[dict[str, int]], int]:
        if not 0 <= self.state.count <= self.capacity:
            raise ValueError("Host sampler result bound differs")
        return (
            {"blocks": self.state.blocks, "min_sp": self.state.min_sp},
            [
                {
                    "basic_blocks": row.basic_blocks,
                    "stack_observed_bytes": row.stack_observed_bytes,
                    "return": row.returned,
                }
                for row in self.records[: self.state.count]
            ],
            self.state.error,
        )

    def close(self) -> None:
        if self.hook.value:
            status = int(uclib.uc_hook_del(self.handle, self.hook))
            if status:
                raise RuntimeError(f"Unicorn hook operation failed: {status}")
            self.hook.value = 0
        self.temporary.cleanup()
