"""Verify the optional dynamic-newlib dependency and explicit worker budgets."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from tools.json_data import int_value, load_object, object_value

ROOT = Path(__file__).resolve().parents[1]
NAME = "worker-memory-v1"
SOURCES = (
    "sdk/src/newlib_threads.c",
    "sdk/src/c_worker_arena.c",
    "sdk/src/newlib_workers_config.c",
)
INPUTS = (
    *SOURCES,
    "sdk/src/c_worker_arena.h",
    "sdk/src/newlib_threads_internal.h",
    "sdk/include/aspex_c_workers.h",
    "sdk/include/aspex_threads.h",
    "sdk/newlib_workers_profile.py",
    "toolchain/build_newlib_threads.py",
    "toolchain/newlib-threads.json",
)


def sha(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def requested(row: dict[str, object], *, standard_c: bool, cxx: bool) -> dict[str, int] | None:
    name = row.get("newlib_profile")
    if name is None:
        if "c_worker_memory" in row:
            raise ValueError("Worker budgets require an explicit newlib_profile")
        return None
    if name != NAME or not standard_c or cxx:
        raise ValueError(
            "worker-memory-v1 requires standard C; the separate C++ profile is unchanged"
        )
    memory = object_value(row.get("c_worker_memory"))
    if set(memory) != {"foreground_bytes", "worker_bytes", "workers"}:
        raise ValueError("Specify all three C worker memory budgets and no unknown fields")
    result = {key: int_value(value) for key, value in memory.items()}
    if not 1 <= result["workers"] <= 8 or any(
        not 1024 <= result[key] <= 262144 or result[key] & 7
        for key in ("foreground_bytes", "worker_bytes")
    ):
        raise ValueError(
            "C arenas require aligned 1..256 KiB regions and one to eight worker slots"
        )
    return result


@dataclass(frozen=True)
class Profile:
    library: Path
    include: Path
    flags: list[str]
    evidence: dict[str, object]


def load(destination: Path | None, compiler: Path, memory: dict[str, int]) -> Profile:
    if destination is None:
        raise ValueError("Build dynamic newlib and provide --newlib-threads-dir")
    destination = destination.resolve()
    receipt = load_object(destination / "receipt.json")
    if (
        receipt.get("schema") != "aspex.newlib-threads.v1"
        or receipt.get("status") != "built"
        or receipt.get("target") != "arm926ej-s-arm-soft"
        or receipt.get("manifest_sha256") != sha(ROOT / "toolchain/newlib-threads.json")
        or receipt.get("compiler_sha256") != sha(compiler)
        or object_value(receipt["symbol_audit"]).get("default_context_and_lock_fallbacks_removed")
        is not True
        or object_value(object_value(receipt["symbol_audit"]).get("libm", {})).get(
            "intentional_impure_ptr_references"
        )
        != []
    ):
        raise ValueError("Dynamic newlib receipt does not match this compiler and pinned profile")
    archives = object_value(receipt["archives"])
    if set(archives) != {"libc.a", "libm.a"}:
        raise ValueError("Dynamic newlib archive set differs")
    for name, record in archives.items():
        path = destination / "lib" / name
        expected = object_value(record)
        if path.stat().st_size != expected["bytes"] or sha(path) != expected["sha256"]:
            raise ValueError("Dynamic newlib archive is missing or changed: " + name)
    headers = object_value(receipt["headers_sha256"])
    if not {"reent.h", "sys/reent.h", "sys/lock.h", "newlib.h"}.issubset(headers):
        raise ValueError("Dynamic newlib headers are incomplete")
    for name, expected_hash in headers.items():
        relative = PurePosixPath(name)
        path = destination / "include" / name
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or not path.resolve().is_relative_to(destination)
        ):
            raise ValueError("Dynamic newlib header escaped its verified directory")
        if sha(path) != expected_hash:
            raise ValueError("Dynamic newlib header changed: " + name)
    flags = [
        "-D__DYNAMIC_REENT__",
        "-DASPEX_NEWLIB_THREADS=1",
        "-DASPEX_C_FOREGROUND_BYTES=" + str(memory["foreground_bytes"]),
        "-DASPEX_C_WORKER_BYTES=" + str(memory["worker_bytes"]),
        "-DASPEX_C_WORKERS=" + str(memory["workers"]),
    ]
    return Profile(
        destination / "lib/libc.a",
        destination / "include",
        flags,
        {
            "name": NAME,
            "memory": memory,
            "archives": archives,
            "receipt_sha256": sha(destination / "receipt.json"),
            "source": receipt["source"],
            "symbol_audit": receipt["symbol_audit"],
            "language_tls": False,
            "worker_files_and_ui": False,
            "original_os_execution_in_this_build": False,
        },
    )


FORBIDDEN = re.compile(
    r"^(?:pthread_|__gthread_|__aeabi_read_tp|__tls_|__atomic_|__sync_|__malloc_av_|__malloc_sbrk_base|_sbrk_r$)"
)


def audit(path: Path, *, linked: bool) -> dict[str, object]:
    with path.open("rb") as source:
        elf = ELFFile(source)
        for section in elf.iter_sections():
            if int(section["sh_flags"]) & 0x400:
                raise ValueError("The explicit-context C profile does not provide language TLS")
        table = elf.get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("A worker profile image requires symbol evidence")
        if not linked:
            return {"tls_sections": 0}
        names = {str(symbol.name) for symbol in table.iter_symbols()}
        bad = {name for name in names if FORBIDDEN.match(name)}
        if bad:
            raise ValueError(
                "Unsupported worker runtime or fallback heap: " + ", ".join(sorted(bad))
            )
        required = {"__getreent", "ax_c_profile_begin", "ax_c_profile_retire", "ax_c_profile_end"}
        if not required.issubset(names):
            raise ValueError("The checked C worker lifecycle is missing from the linked image")
        return {
            "tls_sections": 0,
            "fallback_heap_symbols": [],
            "lifecycle_symbols": sorted(required),
        }
