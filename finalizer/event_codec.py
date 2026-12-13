"""Lossless references for repeated F6 stop registers in the derived journal.

The original RSP stream is untouched. Expansion reproduces every semantic
event, in order, including the original wire sequence. Only an immediately
adjacent unowned-call event may share its following single-step record.
"""

from __future__ import annotations

from typing import Any

from finalizer.raw_directory import require

REFERENCE = "registers_from_stop_wire_seq"
PRECEDING = "preceding_unowned_call"
KINDS = {"original_io_point", "original_io_return", "unowned_original_call"}


class Encoder:
    def __init__(self) -> None:
        self.stop: dict[str, Any] | None = None
        self.pending: dict[str, Any] | None = None

    def push(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        require(REFERENCE not in event and PRECEDING not in event, "Already encoded event")
        rows = []
        if self.pending is not None:
            previous, self.pending = self.pending, None
            if event["kind"] == "single_step":
                return [dict(event, **{PRECEDING: previous})]
            rows.append(previous)
        if event["kind"] == "stop":
            self.stop = event
        elif event["kind"] in KINDS:
            require(
                self.stop is not None
                and event["registers"] == self.stop["registers"]
                and event["thread"] == self.stop["thread"],
                "Referenced event differs from actual stop",
            )
            assert self.stop is not None
            event = {
                key: value for key, value in event.items() if key not in ("registers", "thread")
            }
            event[REFERENCE] = self.stop["wire_seq"]
            if event["kind"] == "unowned_original_call":
                self.pending = event
                return rows
        rows.append(event)
        return rows

    def finish(self) -> list[dict[str, Any]]:
        rows = [self.pending] if self.pending is not None else []
        self.pending = None
        return rows


class Decoder:
    def __init__(self, *, allow_compact: bool) -> None:
        self.allow_compact = allow_compact
        self.stop: dict[str, Any] | None = None

    def one(self, event: dict[str, Any]) -> dict[str, Any]:
        require(PRECEDING not in event, "Nested journal event container")
        if event["kind"] == "stop":
            require(REFERENCE not in event, "A stop cannot reference itself")
            self.stop = event
        if REFERENCE in event:
            require(
                self.allow_compact and self.stop is not None and event["kind"] in KINDS,
                "Invalid stop reference kind or stage",
            )
            assert self.stop is not None
            require(
                event[REFERENCE] == self.stop["wire_seq"] <= event["wire_seq"]
                and "registers" not in event
                and "thread" not in event,
                "Stop reference is stale, forward or ambiguous",
            )
            event = {key: value for key, value in event.items() if key != REFERENCE}
            event.update(registers=self.stop["registers"], thread=self.stop["thread"])
        return event

    def push(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        if PRECEDING not in event:
            return [self.one(event)]
        require(
            self.allow_compact and event["kind"] == "single_step" and REFERENCE not in event,
            "Invalid adjacent event container",
        )
        previous = event[PRECEDING]
        require(
            isinstance(previous, dict)
            and previous.get("kind") == "unowned_original_call"
            and previous["wire_seq"] <= event["wire_seq"],
            "Merged event changed type or chronology",
        )
        after = {key: value for key, value in event.items() if key != PRECEDING}
        return [self.one(previous), self.one(after)]
