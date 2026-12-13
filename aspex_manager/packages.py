"""Install plans use the maintained AXF/AXRT validators and Program encoder."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from aspex_manager.app_transfer import NativeWorkspace
from aspex_manager.protocol import program_name
from runtime.tools.axf import parse
from tools.axrt import parse as parse_runtime


@dataclass(frozen=True)
class Package:
    kind: str
    name: str
    version: int
    app_id: int | None
    bytes: int
    sha256: str
    description: str
    expected_result: int


def inspect(data: bytes) -> Package:
    digest = hashlib.sha256(data).hexdigest()
    if data.startswith(b"\xf7\x01"):
        workspace = NativeWorkspace.parse(data)
        if workspace.embedded_axf is None:
            raise ValueError("A complete .axapp distribution must include its independent AXF")
        app = parse(workspace.embedded_axf).metadata
        return Package(
            "AXAPP",
            workspace.item.name,
            workspace.app_version,
            workspace.app_id,
            len(data),
            digest,
            app["description"],
            workspace.app_id,
        )
    if data.startswith(b"AXRT"):
        runtime = parse_runtime(data)
        version = runtime["module_version"]
        return Package(
            "AXRT",
            "Aspex Runtime",
            version,
            None,
            len(data),
            digest,
            "Independent Runtime for the Rev 19148 Bootstrap",
            version,
        )
    app = parse(data).metadata
    return Package(
        "AXF",
        app["display_name"],
        app["app_version"],
        app["app_id"],
        len(data),
        digest,
        app["description"],
        app["app_id"],
    )


RUNTIME_OPERATIONS = {
    "runtime-status": 0,
    "runtime-disable": 4,
    "runtime-rollback": 5,
    "runtime-remove": 6,
    "sync": 7,
}
APPLICATION_OPERATIONS = {"app-remove": 3, "app-status": 4, "app-disable": 6, "app-enable": 7}


def control_source(action: str, app_id: int | None = None, name: str = "AXSETUP") -> str:
    program_name(name)
    if action in RUNTIME_OPERATIONS:
        if app_id is not None:
            raise ValueError("Runtime operations do not take an application ID")
        command = f"ASPEXRT({RUNTIME_OPERATIONS[action]},0,0)"
    elif action in APPLICATION_OPERATIONS:
        if app_id is None or not 0 < app_id <= 0x7FFFFFFF:
            raise ValueError("A positive 31-bit application ID is required")
        command = f"ASPEXCTL({APPLICATION_OPERATIONS[action]},{app_id})"
    else:
        raise ValueError("Unknown management operation")
    return f"EXPORT\n{name}()\nBEGIN\nRETURN({command});\nEND;\n"
