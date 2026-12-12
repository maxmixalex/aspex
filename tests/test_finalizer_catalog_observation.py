"""Transport ordering: rejection precedes resume and E14 is not execution."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar, cast

from emulator.contracts import ObserverRSP
from finalizer.catalog_observation import (
    POINTS,
    CatalogBindings,
    CatalogMutationObserver,
    catalog_name,
)
from finalizer.catalog_removal import APP_NAME, PATHS
from tests import test_finalizer_catalog_removal as fixtures


class Reader:
    def __init__(self, pc: int, *, same_pc: bool = False, unmapped: bool = False) -> None:
        self.seq = 0
        self.values = {**{f"r{i}": 0 for i in range(16)}, "r13": 0x12000, "r15": pc, "cpsr": 0x133}
        self.steps: list[str] = []
        self.memory: dict[int, bytes] = {}
        self.same_pc, self.unmapped = same_pc, unmapped
        self.points: set[int] = set()

    def regs(self) -> dict[str, int]:
        self.seq += 34
        return dict(self.values)

    def reg(self, index: int) -> int:
        self.seq += 2
        return self.values[f"r{index}"]

    def word(self, address: int) -> int:
        self.seq += 2
        assert address == 0x1BB90
        return 0xA3C4

    def read(self, address: int, count: int) -> bytes:
        self.seq += 2
        if address == self.values["r15"] and count == 8:
            if self.unmapped:
                self.unmapped = False
                raise RuntimeError(("memory read", hex(address), count, "E14"))
            return b"CODECODE"
        result = self.memory[address]
        assert len(result) == count
        return result

    def bp(self, address: int, enabled: bool = True) -> None:
        self.seq += 2
        if enabled:
            self.points.add(address)
        else:
            self.points.discard(address)

    def command(self, text: str) -> str:
        assert text == "s"
        self.steps.append(text)
        self.seq += 2
        if self.same_pc:
            self.same_pc = False
        else:
            self.values["r15"] += 2
        return "T05"


class Binding:
    points: ClassVar = {**POINTS, 0x6B9000: "platform_ensure"}
    spans: ClassVar[dict[str, Any]] = {}
    candidate_sha256 = "b" * 64

    def code(self, pc: int) -> bytes:
        return b"CODECODE"


class OriginalCatalogTransport(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = fixtures.NativeCatalogRemoval()
        self.fixture.setUp()

    def observer(self, reader: Reader, directory: str) -> CatalogMutationObserver:
        return CatalogMutationObserver(
            cast(ObserverRSP, reader),
            Path(directory),
            cast(CatalogBindings, Binding()),
            self.fixture.selection,
        )

    def test_name_ends_before_original_object_padding(self) -> None:
        name = "&Quadratic Explorer"
        prefix = name.encode("utf-16le") + b"\0\0"
        # Real objects may retain pointers and debug padding after their NUL.
        padding = b"\x40\xcc\x03\0\xee\xee\xff\xff\0\x02\0\0\xce\xfa\xad\xde"
        raw = (prefix + padding).ljust(64, b"x")
        self.assertEqual(catalog_name(raw), name)
        with self.assertRaises(UnicodeDecodeError):
            catalog_name((b"A\0\xad\xde\0\0").ljust(64, b"x"))
        with self.assertRaisesRegex(ValueError, "terminator"):
            catalog_name("A".encode("utf-16le") * 32)
        with self.assertRaisesRegex(ValueError, "empty"):
            catalog_name(bytes(64))
        # Byte-wise splitting would mistake this cross-code-unit pair for NUL.
        self.assertEqual(catalog_name((b"A\0\0\x01\0\0").ljust(64, b"x")), "A\u0100")

    def test_boot_observes_fresh_read_before_catalog_mutation_points(self) -> None:
        reader = Reader(0x6B9000)
        with tempfile.TemporaryDirectory() as temporary:
            observer = self.observer(reader, temporary)
            self.assertIn(0x3B0944, reader.points)
            self.assertNotIn(0x3B0828, reader.points)
            self.assertIn(0x10B6AC, reader.points)
            observer.evidence = self.fixture.start()
            observer.sync()
            self.assertIn(0x3B0828, reader.points)
            observer.evidence = self.fixture.complete()
            observer.sync()
            self.assertEqual(reader.points, {0x3B0944, 0x6B9000})
            observer.finalize()

    def test_unmapped_code_does_not_emit_the_semantic_entry(self) -> None:
        reader = Reader(0x6B9000, unmapped=True)
        with tempfile.TemporaryDirectory() as temporary:
            observer = self.observer(reader, temporary)
            observer.process(0x6B9000)
            self.assertEqual(observer.journal.kinds["instruction_unavailable"], 1)
            self.assertEqual(observer.journal.kinds["original_catalog_point"], 0)
            self.assertEqual(reader.steps, ["s"])
            observer.finalize()

    def test_same_pc_does_not_repeat_semantic_ownership(self) -> None:
        reader = Reader(0x6B9000, same_pc=True)
        with tempfile.TemporaryDirectory() as temporary:
            observer = self.observer(reader, temporary)
            observer.process(0x6B9000)
            self.assertEqual(reader.steps, ["s", "s"])
            self.assertEqual(observer.journal.kinds["original_catalog_point"], 1)
            observer.finalize()

    def test_wrong_unlink_slot_rejects_before_any_resume(self) -> None:
        reader = Reader(0x3B089E)
        with tempfile.TemporaryDirectory() as temporary:
            observer = self.observer(reader, temporary)
            observer.evidence = self.fixture.start()
            observer.evidence.typed_begin(2, APP_NAME)
            observer.evidence.unlink_begin(PATHS[2])
            observer.sync()
            reader.values.update(r0=53, r1=1984, r6=191)
            reader.memory[reader.values["r13"] + 8] = self.fixture.selection.raw_slot
            observer.unlink_frame = {"thread": 0xA3C4, "registers": {"r13": 0x12000 + 60}}
            with self.assertRaisesRegex(ValueError, "slot/SFN/cluster"):
                observer.process(0x3B089E)
            self.assertEqual(reader.steps, [])
            self.assertTrue(observer.evidence.unlink_active)
            observer.finalize("expected synthetic identity rejection")

    def test_positive_open_retains_owner_when_constructor_binding_fails(self) -> None:
        reader = Reader(0x201002)
        with tempfile.TemporaryDirectory() as temporary:
            observer = self.observer(reader, temporary)
            entry = {**reader.values, "r14": 0x201003, "r15": 0x3B0944}
            observer.call("file_open", entry, 0xA3C4)
            reader.values["r0"] = 7
            with self.assertRaisesRegex(ValueError, "constructor-bound"):
                observer.returned(reader.values, 0xA3C4)
            self.assertEqual(observer.uncertain_file_owner["descriptor"], 7)  # type: ignore[index]
            self.assertEqual(len(observer.pending), 1)
            self.assertEqual(reader.steps, [])
            observer.finalize("expected synthetic constructor rejection")

    def test_save_requires_closed_semantic_and_transport_owners(self) -> None:
        reader = Reader(0x6B9000)
        with tempfile.TemporaryDirectory() as temporary:
            observer = self.observer(reader, temporary)
            with self.assertRaisesRegex(ValueError, "not closed for SAVE"):
                observer.require_save_ready()
            observer.evidence = self.fixture.complete()
            observer.require_save_ready()
            for attribute, owner in (
                ("pending", [{"name": "file_read"}]),
                ("uncertain_file_owner", {"descriptor": 7}),
                ("constructor", {"descriptor": 7}),
                ("catalog_frame", {"thread": 0xA3C4}),
                ("typed_frame", {"thread": 0xA3C4}),
                ("unlink_frame", {"thread": 0xA3C4}),
                ("failure", "actual rejection"),
            ):
                previous = getattr(observer, attribute)
                setattr(observer, attribute, owner)
                with self.assertRaisesRegex(ValueError, "not closed for SAVE"):
                    observer.require_save_ready()
                setattr(observer, attribute, previous)
            observer.finalize()


if __name__ == "__main__":
    unittest.main()
