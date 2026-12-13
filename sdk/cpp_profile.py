"""Checked opt-in C++17 profile; ordinary C builds do not load its dependencies."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from tools.json_data import load_object, object_value

ROOT = Path(__file__).resolve().parents[1]
NAME = "cpp17-sync-v1"
TARGET_FLAGS = ["-mcpu=arm926ej-s", "-marm", "-mfloat-abi=soft"]
CXX_SUFFIXES = {".cpp", ".cc", ".cxx", ".C"}


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def requested(value: object, sources: Sequence[Path], standard_c: bool) -> bool:
    if value is None:
        if any(source.suffix in CXX_SUFFIXES for source in sources):
            raise ValueError("C++ sources require explicit cxx_profile: " + NAME)
        return False
    if value != NAME or not standard_c:
        raise ValueError("C++ requires standard_c: true and cxx_profile: " + NAME)
    if not any(source.suffix in CXX_SUFFIXES for source in sources):
        raise ValueError("C++ profile requires an explicit .cpp/.cc/.cxx/.C source")
    return True


@dataclass(frozen=True)
class Profile:
    compiler: Path
    flags: list[str]
    archives: list[Path]
    evidence: dict[str, object]


def load(
    destination: Path,
    compiler: Path,
    libc: Path,
    run: Callable[[Sequence[str | Path]], str],
) -> Profile:
    destination = destination.resolve()
    manifest_path = ROOT / "toolchain/cpp-packages.json"
    manifest = load_object(manifest_path)
    receipt = load_object(destination / "receipt.json")
    if receipt.get("manifest_sha256") != digest(manifest_path):
        raise ValueError("C++ dependency receipt is stale; run toolchain/install_cpp.py")
    files = object_value(receipt["files"])
    listing_digest = hashlib.sha256(
        json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if listing_digest != manifest["selected_files_sha256"]:
        raise ValueError("C++ dependency file list does not match the pinned packages")
    for name, expected in files.items():
        relative = PurePosixPath(name)
        path = destination / name
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or not path.resolve().is_relative_to(destination)
        ):
            raise ValueError("C++ dependency path escapes private directory")
        if not path.is_file() or digest(path) != expected:
            raise ValueError("C++ dependency is missing or changed: " + name)
    cxx = compiler.with_name(compiler.name.removesuffix("gcc") + "g++")
    if run([cxx, "-dumpfullversion"]).strip() != manifest["compiler_version"]:
        raise ValueError("C++ profile requires the pinned GCC version")
    if run([cxx, "-dumpmachine"]).strip() != manifest["target"]:
        raise ValueError("C++ profile requires arm-none-eabi")
    if run([cxx, *TARGET_FLAGS, "-print-multi-directory"]).strip() != ".":
        raise ValueError("C++ profile requires the ARM/soft default multilib")
    compiler_files = {
        "gcc": compiler,
        "g++": cxx,
        "cc1plus": Path(run([cxx, "-print-prog-name=cc1plus"]).strip()),
        "libgcc.a": Path(run([cxx, *TARGET_FLAGS, "-print-libgcc-file-name"]).strip()),
        "libc.a": libc,
    }
    expected_files = object_value(manifest["compiler_files"])
    for name, path in compiler_files.items():
        if not path.is_file() or digest(path) != expected_files[name]:
            raise ValueError("C++ compiler/default multilib mismatch: " + name)
    include = destination / "usr/include/newlib/c++/14.2.1"
    archives = [destination / name for name in object_value(manifest["archives"])]
    flags = [
        "-std=c++17",
        "-fno-exceptions",
        "-fno-rtti",
        "-fno-threadsafe-statics",
        "-fno-use-cxa-atexit",
        "-fno-gnu-unique",
        "-nostdinc++",
    ]
    for path in (include, include / "arm-none-eabi", include / "backward"):
        flags += ["-isystem", str(path)]
    return Profile(
        cxx,
        flags,
        archives,
        {
            "name": NAME,
            "compiler": run([cxx, "--version"]).splitlines()[0],
            "compiler_files_sha256": expected_files,
            "manifest_sha256": digest(manifest_path),
            "selected_files_sha256": listing_digest,
            "archives_sha256": manifest["archives"],
            "multilib": ".",
            "exceptions": False,
            "rtti": False,
            "threads": False,
            "stdlib_threads": False,
            "original_os_tasks": "explicit ID6 computation-only callbacks",
            "worker_c_library": False,
            "tls": False,
            "thread_safe_static_init": False,
            "allocation_failure": "terminal_exit_125; nothrow_returns_null",
        },
    )


FORBIDDEN = re.compile(
    r"^(?:_Unwind_|__gxx_personality|__aeabi_unwind_cpp|__aeabi_read_tp|"
    r"__cxa_(?:throw|rethrow|allocate_exception|free_exception|begin_catch|end_catch|"
    r"guard_|thread_atexit|atexit)|__aeabi_atexit|__dso_handle|"
    r"__atomic_|__sync_|pthread_|__gthread_|_ZSt15(?:set|get)_new_handler)"
)


def audit(path: Path, *, linked: bool) -> dict[str, object]:
    """Check TLS before GC; check linked surviving runtime dependencies after GC."""
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        for section in elf.iter_sections():
            if int(section["sh_flags"]) & 0x400:
                raise ValueError("C++ synchronous profile forbids TLS: " + section.name)
        if not linked:
            return {"tls_sections": 0}
        table = elf.get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("C++ image has no symbol table for dependency audit")
        rejected = set()
        checked_failure_stub = False
        for symbol in table.iter_symbols():
            if not FORBIDDEN.match(symbol.name):
                continue
            # The unchanged C port's setjmp boundary already exports a failure
            # personality. Permit only its exact ARM `return _URC_FAILURE;`
            # body, never an unwinder supplied by libgcc/libsupc++ or an app.
            section_index = symbol["st_shndx"]
            if symbol.name == "__aeabi_unwind_cpp_pr0" and isinstance(section_index, int):
                section = elf.get_section(section_index)
                offset = int(symbol["st_value"]) - int(section["sh_addr"])
                body = section.data()[offset : offset + int(symbol["st_size"])]
                if body == bytes.fromhex("0900a0e31eff2fe1"):
                    checked_failure_stub = True
                    continue
            rejected.add(symbol.name)
        if rejected:
            raise ValueError(
                "C++ synchronous profile forbids runtime symbols: " + ", ".join(sorted(rejected))
            )
        return {
            "tls_sections": 0,
            "forbidden_runtime_symbols": [],
            "c_port_ehabi_failure_stub_checked": checked_failure_stub,
            "linked_symbols_checked": table.num_symbols(),
        }
