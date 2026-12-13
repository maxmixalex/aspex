"""Prepare and transfer bounded installation chains without a compiler."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path

from apps.tools.make_installer import (
    SourcePart,
    make_chain_driver,
    make_chain_sources,
    make_stream_sources,
)
from aspex_manager.packages import inspect
from aspex_manager.protocol import StockClient, program_name

REV17818_IDENTITY = bytes.fromhex("fa010000000c000000007904201200000000")


def prepare_stream_packages(
    packages: Sequence[bytes], output: Path, name: str = "AXSETUP"
) -> dict[str, object]:
    """Keep one original Program resident and replace it only after each RUN.

    The original OS cannot reliably retain an entire large native package as
    many parsed Programs. The accepted workflow streams bounded sources into
    native staging instead. A manifest is a sequence, not a batch upload list.
    """
    if not packages:
        raise ValueError("Select at least one package")
    program_name(name)
    descriptions = []
    parts = []
    sources = []
    for blob in packages:
        package = inspect(blob)
        if package.kind == "AXAPP":
            raise ValueError(
                "Import the complete .axapp with Files or send-app; it is not a Program installation stream"
            )
        descriptions.append(
            {
                "kind": package.kind,
                "sha256": package.sha256,
                "file_bytes": package.bytes,
                "app_id": package.app_id,
                "version": package.version,
            }
        )
        sources.extend(make_stream_sources(blob, name, package.kind == "AXRT"))
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / f"{name}.stream.json"
    paths = [output / f"{name}.{number:04d}.ppl" for number in range(1, len(sources) + 1)]
    if any(path.exists() for path in [manifest_path, *paths]):
        raise FileExistsError("Installation sources already exist; choose a new folder")
    for source, path in zip(sources, paths, strict=True):
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(source["text"])
        row: dict[str, object] = {key: value for key, value in source.items() if key != "text"}
        row.update(
            source=path.name,
            source_sha256=hashlib.sha256(source["text"].encode()).hexdigest(),
            source_utf16_bytes=len(source["text"].encode("utf-16le")),
        )
        parts.append(row)
    manifest = {
        "schema": "aspex.program-stream.v1",
        "program_name": name,
        "packages": descriptions,
        "parts": parts,
    }
    with manifest_path.open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2)
        stream.write("\n")
    return {
        "manifest": str(manifest_path),
        "program": name,
        "parts": len(parts),
        "transferred": False,
        "executed": False,
        "expected_result": sources[-1]["expected_result"],
        "next_step": "Transfer, run and verify each numbered source in order; do not batch-upload sources that share one Program name.",
        "packages": [asdict(inspect(blob)) for blob in packages],
    }


def prepare_packages(
    packages: Sequence[bytes],
    output: Path,
    name: str = "AXSETUP",
    *,
    first_helper: int = 1,
) -> dict[str, object]:
    if not packages:
        raise ValueError("Select at least one Runtime or application package")
    program_name(name)
    descriptions = []
    sources: list[SourcePart] = []
    next_helper = first_helper
    for blob in packages:
        package = inspect(blob)
        if package.kind == "AXAPP":
            raise ValueError(
                "Import the complete .axapp with Files or send-app; it is not a Program installation chain"
            )
        chain = make_chain_sources(blob, name, package.kind == "AXRT", first_helper=next_helper)
        next_helper += len(chain["parts"])
        sources.extend(chain["parts"])
        descriptions.append(
            {
                "kind": package.kind,
                "sha256": package.sha256,
                "file_bytes": package.bytes,
                "app_id": package.app_id,
                "version": package.version,
            }
        )
    driver = make_chain_driver(name, sources)
    names = [part["name"] for part in sources] + [name]
    if len(set(names)) != len(names):
        raise ValueError("The launcher and helper Program names must be distinct")
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / f"{name}.chain.json"
    destinations = [output / f"{program}.ppl" for program in names] + [manifest_path]
    if any(path.exists() for path in destinations):
        raise FileExistsError("Installation sources already exist; choose a new output folder")

    def save_source(program: str, text: str) -> dict[str, object]:
        path = output / f"{program}.ppl"
        with path.open("x", encoding="utf-8", newline="\n") as file:
            file.write(text)
        return {
            "source": path.name,
            "source_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "source_utf16_bytes": len(text.encode("utf-16le")),
        }

    parts = []
    for part in sources:
        row: dict[str, object] = {key: value for key, value in part.items() if key != "text"}
        row.update(save_source(part["name"], part["text"]))
        parts.append(row)
    driver_row: dict[str, object] = {key: value for key, value in driver.items() if key != "text"}
    driver_row.update(save_source(name, driver["text"]))
    manifest: dict[str, object] = {
        "schema": "aspex.program-chain.v1",
        "program_name": name,
        "part_bytes": 2048,
        "packages": descriptions,
        "parts": parts,
        "driver": driver_row,
    }
    with manifest_path.open("x", encoding="utf-8") as file:
        json.dump(manifest, file, indent=2)
        file.write("\n")
    return {
        "manifest": str(manifest_path),
        "program": name,
        "helpers": names[:-1],
        "expected_result": driver["expected_result"],
        "transferred": False,
        "executed": False,
        "packages": [asdict(inspect(blob)) for blob in packages],
    }


def prepare_chain(data: bytes, output: Path, name: str = "AXSETUP") -> dict[str, object]:
    return prepare_packages([data], output, name)


def install_package(
    client: StockClient,
    data: bytes,
    output: Path,
    progress: Callable[[str], None] | None = None,
) -> dict[str, object]:
    """Fail before F7 until a physical Bootstrap/ABI preflight is validated.

    The original FA identity is useful evidence, but it does not authenticate
    a Bootstrap. A non-17818 identity must never be treated as authorization
    to install a native package on an otherwise unrecognized stock device.
    """
    package = inspect(data)
    identity = client.identity()
    revision = "Rev 17818" if identity == REV17818_IDENTITY else "this original-OS identity"
    raise ValueError(
        f"Physical native installation of {package.name} is not accepted for {revision}. "
        "A verified Rev 19148 Bootstrap ABI 1.1 is required, and FA alone cannot establish it. "
        "Use prepare to export sources or --model for the verified emulator workflow. "
        "No Program was transferred."
    )
