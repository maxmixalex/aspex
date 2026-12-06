"""Read the checked source-lock fields used to reconstruct the model."""

from pathlib import Path
from typing import TypedDict

from tools.json_data import list_value, load_object, object_value, str_value


class SourceFile(TypedDict):
    path: str
    sha256: str


class SourceLock(TypedDict):
    source_pins: dict[str, str]
    repositories: dict[str, str]
    model_revision: str
    upstream_patch_order: list[SourceFile]
    aspex_patch_order: list[SourceFile]
    critical_model_files: list[SourceFile]
    overlay_files: list[str]
    configure_flags: list[str]


def load_source_lock(path: Path) -> SourceLock:
    source = load_object(path)

    def strings(key: str) -> dict[str, str]:
        return {name: str_value(value) for name, value in object_value(source[key]).items()}

    def files(key: str) -> list[SourceFile]:
        records: list[SourceFile] = []
        for value in list_value(source[key]):
            row = object_value(value)
            records.append({"path": str_value(row["path"]), "sha256": str_value(row["sha256"])})
        return records

    return {
        "source_pins": strings("source_pins"),
        "repositories": strings("repositories"),
        "model_revision": str_value(source["model_revision"]),
        "upstream_patch_order": files("upstream_patch_order"),
        "aspex_patch_order": files("aspex_patch_order"),
        "critical_model_files": files("critical_model_files"),
        "overlay_files": [str_value(value) for value in list_value(source["overlay_files"])],
        "configure_flags": [str_value(value) for value in list_value(source["configure_flags"])],
    }
