# SPDX-License-Identifier: GPL-2.0-or-later
"""Typed boundary for the optional Unicorn instruction fixture dependency."""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module
from typing import Protocol, cast


class ArmMachine(Protocol):
    def ctl_set_cpu_model(self, model: int) -> None: ...
    def mem_map(self, address: int, size: int) -> None: ...
    def mem_read(self, address: int, size: int) -> bytes: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def hook_add(
        self,
        kind: int,
        callback: Callable[[ArmMachine, int, int, object], None],
        *,
        begin: int = 1,
        end: int = 0,
    ) -> object: ...
    def emu_start(self, begin: int, until: int, *, count: int) -> None: ...


def create_machine(architecture: int, mode: int) -> ArmMachine:
    constructor = cast(Callable[[int, int], ArmMachine], import_module("unicorn").Uc)
    return constructor(architecture, mode)
