"""Bounded reader for Rev 19148's serialized calculator values.

The stock serializer at 0x136DC2 writes tagged object headers followed by
children. Stored pointers are presence markers, not portable addresses. The
reader at 0x13698C reconstructs them and resolves a type-8 command's UTF-16 name
through 0x12F446. That name, rather than an incidental string occurrence, is
the persistent dependency on the Aspex Bootstrap.

This module never executes calculator input and never interprets a stored
pointer as a host address. Traversal is iterative; nesting is bounded by the
input's actual bytes rather than Python's recursion limit.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

EXTENDED_COMMANDS = frozenset(("ASPEX", "ASPEXCTL", "ASPEXPUT", "ASPEXRT"))


class ValueFormatError(ValueError):
    """The input does not have the verified serialized-value layout."""


@dataclass(frozen=True)
class CommandReference:
    name: str
    object_offset: int
    name_offset: int


@dataclass(frozen=True)
class ValueNode:
    kind: int
    start: int
    header_end: int
    end: int
    children: tuple[int, ...]
    has_callee: bool
    command: str | None
    command_start: int | None


@dataclass(frozen=True)
class ValueTree:
    data: bytes
    nodes: tuple[ValueNode, ...]

    @property
    def references(self) -> tuple[CommandReference, ...]:
        return tuple(
            CommandReference(node.command, node.start, node.command_start)
            for node in self.nodes
            if node.command is not None
            and node.command in EXTENDED_COMMANDS
            and node.command_start is not None
        )


@dataclass
class _Node:
    kind: int
    start: int
    header_end: int
    end: int = 0
    children: list[int] = field(default_factory=list)
    has_callee: bool = False
    command: str | None = None
    command_start: int | None = None


def _need(data: bytes, at: int, size: int) -> None:
    if size < 0 or at < 0 or at > len(data) or size > len(data) - at:
        raise ValueFormatError(f"Truncated calculator value at byte {at}")


def _u16(data: bytes, at: int) -> int:
    _need(data, at, 2)
    return int.from_bytes(data[at : at + 2], "little")


def _u32(data: bytes, at: int) -> int:
    _need(data, at, 4)
    return int.from_bytes(data[at : at + 4], "little")


def _terminated(data: bytes, at: int) -> int:
    while True:
        _need(data, at, 2)
        if data[at : at + 2] == b"\0\0":
            return at + 2
        at += 2


def parse_value(data: bytes) -> ValueTree:
    """Parse exactly one original value, rejecting trailers and unknown tags."""
    nodes: list[_Node] = []
    # A task is (operation, parent/node index); -1 denotes the root value.
    tasks: list[tuple[str, int]] = [("value", -1)]
    at = 0
    while tasks:
        operation, index = tasks.pop()
        if operation == "close":
            nodes[index].end = at
            continue
        if operation == "command":
            node = nodes[index]
            node.command_start = at
            end = _terminated(data, at)
            try:
                node.command = data[at : end - 2].decode("utf-16le")
            except UnicodeError as exc:
                raise ValueFormatError("Invalid UTF-16 command name") from exc
            # The original reader copies into a 64-byte automatic buffer.
            if end - at > 64 or end - at == 2:
                raise ValueFormatError("Command name does not fit the original rebind buffer")
            at = end
            continue
        _need(data, at, 4)
        start = at
        kind = data[at]
        child_count = 0
        has_callee = False
        has_command = False
        if data[at : at + 4] == b"\xff" * 4:
            if len(data) - at != 4:
                raise ValueFormatError("The stock reader only accepts a final null value")
            kind = -1
            size = 4
        elif kind in (0, 1, 3, 5):
            size = {0: 16, 1: 8, 3: 32, 5: 4}[kind]
        elif kind == 2:
            size = 8 + 2 * _u16(data, at + 4)
            _need(data, at, size)
            if data[at + size - 2 : at + size] != b"\0\0":
                raise ValueFormatError("String terminator differs from its length")
        elif kind == 4:
            _need(data, at, 16)
            elements = _u32(data, at + 8) * _u32(data, at + 12)
            size = 16 + elements * (16 if data[at + 1] & 0x10 else 8)
        elif kind in (6, 10):
            child_count = _u16(data, at + 4)
            size = 8 + 4 * child_count
        elif kind == 7:
            _need(data, at, 8)
            size = 10 + 2 * (data[at + 3] + data[at + 4])
            _need(data, at, size)
            if data[at + size - 2 : at + size] != b"\0\0":
                raise ValueFormatError("Identifier terminator differs from its length")
        elif kind == 8:
            _need(data, at, 12)
            child_count = data[at + 3]
            size = 12 + 4 * child_count
            has_callee = bool(_u32(data, at + 4))
            has_command = bool(_u32(data, at + 8))
        elif kind == 9:
            _need(data, at, 10)
            size = 12 + 2 * data[at + 3] + data[at + 8]
            child_count = 1
        elif kind == 11:
            _need(data, at, 8)
            end = at + 8
            strings = data[at + 3] + int(bool(data[at + 1] & 4)) + 1
            for _ in range(strings):
                end = _terminated(data, end)
            size = end - at
            child_count = 1
        else:
            raise ValueFormatError(f"Unknown calculator value tag {kind} at byte {at}")
        _need(data, at, size)
        if child_count > (len(data) - at - size) // 4:
            raise ValueFormatError("Child count exceeds the remaining serialized bytes")
        node = _Node(kind, start, start + size, has_callee=has_callee)
        node_index = len(nodes)
        nodes.append(node)
        if index >= 0:
            nodes[index].children.append(node_index)
        at += size
        tasks.append(("close", node_index))
        tasks.extend(("value", node_index) for _ in range(child_count))
        if has_command:
            tasks.append(("command", node_index))
        if has_callee:
            tasks.append(("value", node_index))
    if at != len(data):
        raise ValueFormatError(f"Unexpected bytes after calculator value at byte {at}")
    return ValueTree(
        data,
        tuple(
            ValueNode(
                node.kind,
                node.start,
                node.header_end,
                node.end,
                tuple(node.children),
                node.has_callee,
                node.command,
                node.command_start,
            )
            for node in nodes
        ),
    )


def unbind_native_calls(
    data: bytes, commands: frozenset[str] = EXTENDED_COMMANDS
) -> tuple[bytes, tuple[CommandReference, ...]]:
    """Replace extended descriptor bindings with ordinary unresolved name calls.

    The call's argument count, argument values and surrounding object graph
    are retained. Pure stock can deserialize these names without a Bootstrap
    descriptor. Calling them still requires an implementation; this operation
    does not substitute a result or pretend native functionality is available.

    Exact originals must be archived before publishing this transformation.
    A bound command with an additional callee is outside the accepted Aspex
    call shape and is rejected instead of discarding either dependency.
    """
    tree = parse_value(data)
    if not commands <= EXTENDED_COMMANDS:
        raise ValueFormatError("Unknown selected native command")
    references = tuple(item for item in tree.references if item.name in commands)
    if not references:
        return data, references
    edits: list[tuple[int, int, bytes]] = []
    for node in tree.nodes:
        if node.command is None or node.command not in commands:
            continue
        if node.has_callee or node.command_start is None:
            raise ValueFormatError("Extended command has an additional callee; migration blocked")
        encoded = node.command.encode("utf-16le")
        units = len(encoded) // 2
        identifier = bytes((7, 1, 0, 0, units, 0, 0, 0)) + encoded + b"\0\0"
        header = bytearray(data[node.start : node.header_end])
        struct.pack_into("<II", header, 4, 1, 0)
        name_end = node.command_start + len(encoded) + 2
        edits.append((node.start, name_end, bytes(header) + identifier))
    # Each edit covers only a call header and its command name, never a child.
    # Nested calls therefore remain independent and keep their byte order.
    out = bytearray()
    cursor = 0
    for start, end, replacement in sorted(edits):
        if start < cursor:
            raise ValueFormatError("Overlapping serialized command records")
        out.extend(data[cursor:start])
        out.extend(replacement)
        cursor = end
    out.extend(data[cursor:])
    result = bytes(out)
    if any(item.name in commands for item in parse_value(result).references):
        raise ValueFormatError("Migration left an extended descriptor binding")
    return result, references
