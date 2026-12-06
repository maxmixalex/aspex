"""Checked JSON boundaries for host tools.

JSON input starts as ``object``. Callers narrow the fields they consume, rather
than allowing an untyped decoder result to disable checking of the whole tool.
Known in-memory records should use their own TypedDict or dataclass contracts.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import cast


def object_value(value: object, label: str = "JSON object") -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise TypeError(f"{label} must be an object with string keys")
    return cast(dict[str, object], value)


def list_value(value: object, label: str = "JSON array") -> list[object]:
    if not isinstance(value, list):
        raise TypeError(f"{label} must be an array")
    return cast(list[object], value)


def int_value(value: object, label: str = "JSON integer") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{label} must be an integer")
    return value


def float_value(value: object, label: str = "JSON number") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def str_value(value: object, label: str = "JSON string") -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a string")
    return value


def bool_value(value: object, label: str = "JSON boolean") -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"{label} must be a boolean")
    return value


def load_object(path: Path) -> dict[str, object]:
    decoded: object = json.loads(path.read_text(encoding="utf-8"))
    return object_value(decoded, str(path))


def decode_object(data: str | bytes, label: str = "JSON object") -> dict[str, object]:
    decoded: object = json.loads(data)
    return object_value(decoded, label)
