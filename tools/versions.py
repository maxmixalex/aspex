"""Explicit host-distribution and native Runtime release identities."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from tools.json_data import object_value, str_value

VERSION_PATTERN = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"


@dataclass(frozen=True)
class ProjectVersions:
    distribution: str
    runtime: str
    runtime_module: int


def module_version(version: str) -> int:
    """Encode the existing AXRT 16/8/8-bit version fields without truncation."""
    if re.fullmatch(VERSION_PATTERN, version) is None:
        raise ValueError("The Runtime requires a numeric major.minor.patch version")
    major, minor, patch = (int(part) for part in version.split("."))
    if major > 0xFFFF or minor > 0xFF or patch > 0xFF:
        raise ValueError("Runtime version components exceed the AXRT version fields")
    result = (major << 16) | (minor << 8) | patch
    if not result:
        raise ValueError("AXRT does not accept a zero Runtime module version")
    return result


def project_versions(root: Path) -> ProjectVersions:
    metadata = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    distribution = str_value(object_value(metadata["project"])["version"])
    if re.fullmatch(VERSION_PATTERN, distribution) is None:
        raise ValueError("The distribution requires a numeric major.minor.patch version")
    configuration = object_value(object_value(metadata["tool"])["aspex"])
    runtime = str_value(configuration["runtime-version"])
    return ProjectVersions(distribution, runtime, module_version(runtime))
