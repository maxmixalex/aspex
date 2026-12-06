#!/usr/bin/env python3
"""Shared read-only observations and ordinary front-panel input helpers.

The active entry point is catalog/tools/observe_catalog.py. Subclasses discover
real code addresses and implement process(); these helpers never supply a
guest call target or mutate executable bytes.
"""

import hashlib
import json
import time
from pathlib import Path

from emulator.contracts import Call, MemoryHex, ObserverRSP, Snapshot
from emulator.input_keys import LETTERS


def sha(path: str | Path) -> str:
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n")


def signed(v: int) -> int:
    return v if v < 0x80000000 else v - 0x100000000


def text_actions(value: str) -> list[str]:
    out = []
    simple = {
        "(": "key:bracket_left",
        ")": "key:bracket_right",
        ",": "key:comma",
        ".": "key:dot",
        "+": "key:kp_add",
        "-": "key:minus",
        "*": "key:asterisk",
        "/": "key:slash",
        "\n": "key:ret",
    }
    pair = {
        ";": ["key:a", "click:negative"],
        ":": ["key:a", "key:dot"],
        "=": ["key:shift", "key:dot"],
        "{": ["key:shift", "key:8"],
        "}": ["key:shift", "key:9"],
        '"': ["key:a", "key:0"],
    }
    for ch in value:
        if ch in LETTERS:
            out += ["key:a", LETTERS[ch]]
        elif ch.isdigit():
            out.append("key:" + ch)
        elif ch in simple:
            out.append(simple[ch])
        elif ch in pair:
            out += pair[ch]
        else:
            raise ValueError(("unsupported normal front-panel character", ch))
    return out


class Observer:
    r: ObserverRSP
    out: Path
    active: set[int]
    calls: list[Call]
    pending: list[Call]
    events: list[object]
    last_save: float

    def bp(self, a: int, on: bool = True) -> None:
        a &= ~1
        if on and a not in self.active:
            self.r.bp(a)
            self.active.add(a)
        if not on and a in self.active:
            self.r.bp(a, False)
            self.active.remove(a)

    def read(self, a: int, n: int) -> MemoryHex:
        try:
            return self.r.read(a, n).hex()
        except RuntimeError as exc:
            return {"unmapped": str(exc)}

    def snap(self) -> Snapshot:
        r = self.r
        g = r.regs()
        return {
            "registers": g,
            "thread": r.word(0x1BB90),
            "allocation_count": r.word(0x1939C),
            "wire_seq": r.seq,
            "code_hex": self.read(g["r15"], 8),
        }

    def utf16(self, a: int) -> str:
        out = bytearray()
        for i in range(64):
            try:
                b = self.r.read(a + 2 * i, 2)
            except RuntimeError:
                break
            if b == b"\0\0":
                break
            out.extend(b)
        return out.decode("utf-16le", errors="replace")

    def save(self, force: bool = False) -> None:
        # Retain every observation in memory and the complete RSP wire stream.
        # Rewriting a growing multi-MiB JSON at every CPU stop made ordinary
        # installer Programs hit host-only observation time limits. Flush at
        # bounded intervals, at each command boundary, and on every exit.
        now = time.monotonic()
        if not force and now - self.last_save < 0.5:
            return
        path = self.out / "observations.json"
        temporary = self.out / "observations.tmp"
        save(temporary, {"calls": self.calls, "pending": self.pending, "events": self.events})
        temporary.replace(path)
        self.last_save = now

    def until(self, seconds: float, already: bool = False) -> None:
        end = time.monotonic() + seconds
        if already:
            self.r.wait_running(max(0.001, min(seconds, 0.08)))
        while time.monotonic() < end:
            if self.r.reg(15) in self.active:
                self.process()
            self.r.run(max(0.001, min(0.25, end - time.monotonic())))
        if self.r.reg(15) in self.active:
            self.process()
        self.save(force=True)

    def until_virtual(self, microseconds: int, already: bool = False) -> dict[str, int]:
        # DIGCTL_MICROSECONDS is a read-only low32 virtual-clock counter in the
        # pinned model. Wall time is only a timeout, never an input-delay proof.
        if already:
            self.r.wait_running(0.001)
        start = self.r.word(0x8001C0C0)
        deadline = time.monotonic() + 120
        while True:
            if self.r.reg(15) in self.active:
                self.process()
            now = self.r.word(0x8001C0C0)
            elapsed = (now - start) & 0xFFFFFFFF
            if elapsed >= microseconds:
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("normal input virtual-clock wait exceeded host bound")
            self.r.run(min(0.005, max(0.001, (microseconds - elapsed) / 1000000)))
        self.save(force=True)
        return {
            "start_us": start,
            "end_us": now,
            "elapsed_us": elapsed,
            "requested_us": microseconds,
        }

    def process(self) -> None:
        raise NotImplementedError("A concrete observer must process real CPU stops")
