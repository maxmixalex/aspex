"""Compose passive Catalog and foreground observers before ordinary input.

The physical input helper can issue an RSP continue directly. Its observer must
therefore drain both owners' actual stops, including a new stop reached by the
other owner's single step, before it hands execution back to that helper.
"""

from __future__ import annotations

import time
from typing import Any

from finalizer.catalog_observation import CatalogMutationObserver
from finalizer.raw_directory import require


class CombinedCatalogObserver:
    def __init__(self, foreground: Any, guard: CatalogMutationObserver) -> None:
        require(foreground.r is guard.r, "Catalog observers have different transports")
        self.foreground, self.guard, self.r = foreground, guard, foreground.r

    @property
    def active(self) -> set[int]:
        require(
            not self.foreground.active & self.guard.active,
            "Two observation owners claimed one breakpoint",
        )
        return set(self.foreground.active) | self.guard.active

    def process(self) -> None:
        deadline = time.monotonic() + 30
        for _ in range(256):
            pc = self.r.reg(15)
            if pc not in self.active:
                return
            require(
                time.monotonic() < deadline,
                "Combined ordinary-stop drain exceeded its host bound",
            )
            if pc in self.guard.active:
                try:
                    self.guard.process(pc)
                except Exception as error:
                    self.guard.failure = repr(error)
                    self.guard.record(
                        "guard_rejected", failure=repr(error), state=self.guard.evidence.summary()
                    )
                    raise
            else:
                self.foreground.process()
        raise ValueError("Combined ordinary-stop drain exceeded its stop bound")

    def until_virtual(self, microseconds: int) -> dict[str, int]:
        # The foreground's ordinary loop delegates run() to the pre-boot
        # CatalogRSP, which processes guard stops and returns foreground ones.
        value: dict[str, int] = self.foreground.until_virtual(microseconds)
        return value
