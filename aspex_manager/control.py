"""Exact management Program plans; execution belongs to a verified backend."""

from __future__ import annotations

from dataclasses import dataclass

from apps.tools.make_installer import ExpectedCall, program_name
from aspex_manager.packages import APPLICATION_OPERATIONS, RUNTIME_OPERATIONS, control_source

CONTROL_ACTIONS = tuple(sorted((*RUNTIME_OPERATIONS, *APPLICATION_OPERATIONS)))


@dataclass(frozen=True)
class ControlPlan:
    action: str
    name: str
    app_id: int | None
    source: str
    expected_call: ExpectedCall
    variable_result: bool

    @property
    def expected_result(self) -> int | None:
        return None if self.variable_result else self.expected_call["result"]


def prepare_control(action: str, app_id: int | None = None, name: str = "AXSETUP") -> ControlPlan:
    program_name(name)
    if app_id is not None and type(app_id) is not int:
        raise ValueError("Application IDs must be integers, not booleans or strings")
    source = control_source(action, app_id, name)
    if action in RUNTIME_OPERATIONS:
        call: ExpectedCall = {
            "command": "ASPEXRT",
            "operation": RUNTIME_OPERATIONS[action],
            "offset": 0,
            "result": 0,
        }
    else:
        assert app_id is not None
        call = {
            "command": "ASPEXCTL",
            "operation": APPLICATION_OPERATIONS[action],
            "offset": app_id,
            "result": app_id,
        }
    return ControlPlan(
        action,
        name,
        app_id,
        source,
        call,
        action in ("runtime-status", "runtime-rollback", "app-status"),
    )
