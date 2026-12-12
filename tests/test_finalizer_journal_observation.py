"""No-progress transport stops cannot duplicate original journal ownership."""

from __future__ import annotations

import unittest
from typing import Any, cast

from emulator.contracts import ObserverRSP
from finalizer.observe_journal_trial import step_past_stop


class Reader:
    def __init__(self, repeats: int = 0, change: str = "") -> None:
        self.seq = 0
        self.values = {
            **{f"r{i}": 0 for i in range(16)},
            "r13": 0x12000,
            "r15": 0x108720,
            "cpsr": 0x133,
        }
        self.thread = 0xA3C4
        self.stack = bytes(32)
        self.repeats, self.change = repeats, change
        self.steps = 0
        self.breakpoint = True

    def regs(self) -> dict[str, int]:
        self.seq += 34
        return dict(self.values)

    def reg(self, index: int) -> int:
        self.seq += 2
        return self.values[f"r{index}"]

    def word(self, address: int) -> int:
        assert address == 0x1BB90
        self.seq += 2
        return self.thread

    def read(self, address: int, count: int) -> bytes:
        assert address == 0x12000 and count == 32
        self.seq += 2
        return self.stack

    def bp(self, address: int, enabled: bool = True) -> None:
        assert address == 0x108720 and not enabled
        self.seq += 2
        self.breakpoint = False

    def command(self, text: str) -> str:
        assert text == "s" and not self.breakpoint
        self.seq += 2
        self.steps += 1
        if self.steps > self.repeats:
            self.values["r15"] += 2
        elif self.change == "register":
            self.values["r0"] += 1
        elif self.change == "cpsr":
            self.values["cpsr"] ^= 0x80
        elif self.change == "thread":
            self.thread += 4
        elif self.change == "stack":
            self.stack = bytes([1]) + bytes(31)
        return "E14" if self.change == "response" else "T05"


class JournalTransport(unittest.TestCase):
    def run_step(self, reader: Reader) -> list[dict[str, Any]]:
        evidence: list[dict[str, Any]] = []
        step_past_stop(cast(ObserverRSP, reader), 0x108720, evidence)
        return evidence

    def test_normal_step_and_bounded_unchanged_retry(self) -> None:
        for repeats in (0, 1, 7):
            with self.subTest(repeats=repeats):
                reader = Reader(repeats)
                evidence = self.run_step(reader)
                self.assertEqual(reader.steps, repeats + 1)
                self.assertEqual(len(evidence), repeats)
                self.assertEqual(reader.reg(15), 0x108722)

    def test_changed_ownership_is_not_retried(self) -> None:
        for change in ("register", "cpsr", "thread", "stack"):
            with self.subTest(change=change):
                reader = Reader(1, change)
                evidence: list[dict[str, Any]] = []
                with self.assertRaisesRegex(ValueError, "changed registers, task or stack"):
                    step_past_stop(cast(ObserverRSP, reader), 0x108720, evidence)
                self.assertEqual(reader.steps, 1)
                self.assertEqual(len(evidence), 1)

    def test_exhausted_or_invalid_stop_never_resumes_again(self) -> None:
        for repeats, change, message, count in [
            (8, "", "no progress", 8),
            (1, "response", "did not stop", 1),
        ]:
            with self.subTest(change=change):
                reader = Reader(repeats, change)
                with self.assertRaisesRegex(ValueError, message):
                    self.run_step(reader)
                self.assertEqual(reader.steps, count)

    def test_stale_boundary_rejected_without_resume(self) -> None:
        reader = Reader()
        reader.values["r15"] += 2
        with self.assertRaisesRegex(ValueError, "moved before resume"):
            self.run_step(reader)
        self.assertEqual(reader.steps, 0)
        self.assertTrue(reader.breakpoint)
