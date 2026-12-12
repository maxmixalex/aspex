"""Reject incomplete, changed or silently shared C worker dependencies."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sdk import newlib_workers_profile as profile
from toolchain.build_newlib_threads import audit_symbols, verify_archive


class NewlibWorkersProfileTests(unittest.TestCase):
    def test_profile_requires_all_explicit_budgets(self) -> None:
        row: dict[str, object] = {
            "newlib_profile": profile.NAME,
            "c_worker_memory": {"foreground_bytes": 8192, "worker_bytes": 4096, "workers": 2},
        }
        self.assertEqual(profile.requested(row, standard_c=True, cxx=False), row["c_worker_memory"])
        for changed in (
            {"newlib_profile": "auto"},
            {"c_worker_memory": {"workers": 2}},
            {"c_worker_memory": {"foreground_bytes": 1025, "worker_bytes": 4096, "workers": 2}},
            {"c_worker_memory": {"foreground_bytes": 8192, "worker_bytes": 4096, "workers": 0}},
        ):
            with self.assertRaises(ValueError):
                profile.requested({**row, **changed}, standard_c=True, cxx=False)
        for standard_c, cxx in ((False, False), (True, True)):
            with self.assertRaises(ValueError):
                profile.requested(row, standard_c=standard_c, cxx=cxx)
        with self.assertRaises(ValueError):
            profile.requested(
                {"c_worker_memory": row["c_worker_memory"]}, standard_c=True, cxx=False
            )
        self.assertIsNone(profile.requested({}, standard_c=True, cxx=False))

    def test_symbol_audit_rejects_noop_lock_and_shared_context(self) -> None:
        rows = [f"libc.a:libc_a-f{i}.o: U __getreent" for i in range(100)]
        rows += [f"libc.a:libc_a-f{i}.o: U __retarget_lock_acquire" for i in range(20)]
        rows += ["libc.a:libc_a-reent.o: U _impure_ptr"]
        text = "\n".join(rows)
        self.assertTrue(audit_symbols(text)["default_context_and_lock_fallbacks_removed"])
        for extra in (
            "libc.a:bad.o: T __getreent",
            "libc.a:bad.o: T __retarget_lock_acquire",
            "libc.a:bad.o: U _impure_ptr",
        ):
            with self.assertRaises(ValueError):
                audit_symbols(text + "\n" + extra)
        with self.assertRaises(ValueError):
            audit_symbols("libc.a:libc_a-reent.o: U _impure_ptr")
        self.assertEqual(
            audit_symbols("libm.a:signgam.o: U __getreent", math=True)["getreent_references"], 1
        )
        with self.assertRaises(ValueError):
            audit_symbols("libm.a:signgam.o: U _impure_ptr", math=True)

    def test_changed_archive_and_receipt_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            archive = base / "source.tar.gz"
            archive.write_bytes(b"fixture")
            manifest: dict[str, object] = {"bytes": 7, "sha256": profile.sha(archive)}
            verify_archive(archive, manifest)
            archive.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                verify_archive(archive, manifest)
            (base / "receipt.json").write_text(json.dumps({"schema": "unverified"}))
            with self.assertRaises(ValueError):
                profile.load(base, archive, {})
            with self.assertRaises(ValueError):
                profile.load(None, archive, {})

    def test_changed_header_and_escape_are_rejected(self) -> None:
        # Verify the actual dependency verifier with small stand-in archive
        # bytes; no prebuilt library or fabricated target execution is used.
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "lib").mkdir()
            (base / "include/sys").mkdir(parents=True)
            compiler = base / "gcc"
            compiler.write_bytes(b"compiler")
            for name in ("libc.a", "libm.a"):
                (base / "lib" / name).write_bytes(name.encode())
            headers = dict.fromkeys(("reent.h", "sys/reent.h", "sys/lock.h", "newlib.h"), "header")
            for name in headers:
                (base / "include" / name).write_text("header")
            receipt: dict[str, object] = {
                "schema": "aspex.newlib-threads.v1",
                "status": "built",
                "target": "arm926ej-s-arm-soft",
                "manifest_sha256": profile.sha(profile.ROOT / "toolchain/newlib-threads.json"),
                "compiler_sha256": profile.sha(compiler),
                "source": {},
                "symbol_audit": {
                    "default_context_and_lock_fallbacks_removed": True,
                    "libm": {"intentional_impure_ptr_references": []},
                },
                "archives": {
                    name: {"bytes": 6, "sha256": profile.sha(base / "lib" / name)}
                    for name in ("libc.a", "libm.a")
                },
                "headers_sha256": {name: profile.sha(base / "include" / name) for name in headers},
            }
            memory = {"foreground_bytes": 8192, "worker_bytes": 4096, "workers": 2}
            (base / "receipt.json").write_text(json.dumps(receipt))
            with patch.object(profile, "load_object", return_value=receipt):
                self.assertEqual(profile.load(base, compiler, memory).library, base / "lib/libc.a")
                (base / "include/reent.h").write_text("changed")
                with self.assertRaises(ValueError):
                    profile.load(base, compiler, memory)
                (base / "include/reent.h").write_text("header")
                receipt["headers_sha256"] = {**receipt["headers_sha256"], "../escape": "unused"}  # type: ignore[dict-item]
                with self.assertRaises(ValueError):
                    profile.load(base, compiler, memory)


if __name__ == "__main__":
    unittest.main()
