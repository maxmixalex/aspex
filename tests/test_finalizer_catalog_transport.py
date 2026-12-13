"""The last stopped owner must be checked before an input helper resumes."""

from __future__ import annotations

import unittest
from typing import Any, cast

from finalizer.catalog_observation import CatalogMutationObserver
from finalizer.catalog_transport import CombinedCatalogObserver


class Reader:
    def __init__(self) -> None:
        self.pc = 1
        self.processed: list[tuple[str, int]] = []

    def reg(self, number: int) -> int:
        assert number == 15
        return self.pc


class Guard:
    def __init__(self, reader: Reader) -> None:
        self.r = reader
        self.active = {1, 3}
        self.failure = None
        self.evidence = self
        self.rejected: list[dict[str, Any]] = []
        self.fail = False

    def process(self, pc: int) -> None:
        if self.fail:
            raise ValueError("Actual identity rejected before continue")
        self.r.processed.append(("guard", pc))
        self.r.pc += 1

    def summary(self) -> dict[str, Any]:
        return {"owner_retained": True}

    def record(self, kind: str, **data: Any) -> None:
        self.rejected.append({"kind": kind, **data})


class Foreground:
    def __init__(self, reader: Reader) -> None:
        self.r = reader
        self.active = {2}

    def process(self) -> None:
        self.r.processed.append(("foreground", self.r.pc))
        self.r.pc += 1

    def until_virtual(self, duration: int) -> dict[str, int]:
        return {"requested_us": duration, "elapsed_us": duration}


class CombinedCatalogTransport(unittest.TestCase):
    def setUp(self) -> None:
        self.reader = Reader()
        self.guard = Guard(self.reader)
        self.foreground = Foreground(self.reader)
        self.observer = CombinedCatalogObserver(
            self.foreground, cast(CatalogMutationObserver, self.guard)
        )

    def test_drains_guard_foreground_and_new_guard_stop_in_order(self) -> None:
        self.observer.process()
        self.assertEqual(self.reader.processed, [("guard", 1), ("foreground", 2), ("guard", 3)])
        self.assertEqual(self.reader.pc, 4)
        self.assertEqual(self.observer.until_virtual(180000)["elapsed_us"], 180000)

    def test_overlap_or_different_transport_rejects_without_progress(self) -> None:
        self.foreground.active.add(1)
        with self.assertRaisesRegex(ValueError, "Two observation owners"):
            self.observer.process()
        self.assertEqual(self.reader.processed, [])
        with self.assertRaisesRegex(ValueError, "different transports"):
            CombinedCatalogObserver(Foreground(Reader()), cast(CatalogMutationObserver, self.guard))

    def test_rejected_guard_preserves_owner_and_never_advances_foreground(self) -> None:
        self.guard.fail = True
        with self.assertRaisesRegex(ValueError, "identity rejected"):
            self.observer.process()
        self.assertEqual(self.reader.processed, [])
        self.assertEqual(self.reader.pc, 1)
        self.assertIsNotNone(self.guard.failure)
        self.assertTrue(self.guard.rejected[0]["state"]["owner_retained"])

    def test_foreground_failure_cannot_be_converted_to_guard_success(self) -> None:
        self.reader.pc = 2

        def fail() -> None:
            raise RuntimeError("Actual foreground failure")

        self.foreground.process = fail  # type: ignore[method-assign]
        with self.assertRaisesRegex(RuntimeError, "foreground failure"):
            self.observer.process()
        self.assertEqual(self.reader.processed, [])


if __name__ == "__main__":
    unittest.main()
