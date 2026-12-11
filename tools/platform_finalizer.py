"""Firmware-free reviewed finalizer program members in the existing platform ZIP."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path, PurePosixPath

from tools.json_data import decode_object, int_value, object_value, str_value

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = "finalizer/program-qualification.json"
COMPONENT = "finalizer/component/"
TEMPLATE = "finalizer/template/"
FIXED_MEMBERS = (
    PROGRAM,
    COMPONENT + "build.json",
    COMPONENT + "purge-core.axrt",
    COMPONENT + "purge-core.elf",
    TEMPLATE + "template.json",
    TEMPLATE + "addon.bin",
    TEMPLATE + "addon.elf",
)


def source_name(name: str) -> None:
    path = PurePosixPath(name)
    if (
        path.is_absolute()
        or not path.parts
        or str(path) != name
        or ".." in path.parts
        or "\\" in name
        or ":" in name
        or path.parts[0]
        not in {
            "bootstrap",
            "catalog",
            "finalizer",
            "firmware",
            "hardware",
            "integration",
            "migration",
            "runtime",
            "sdk",
            "services",
            "tools",
        }
        or path.suffix not in {".py", ".c", ".h", ".S", ".ld", ".json"}
        or {"inputs", "build", "tests", "__pycache__"}.intersection(path.parts)
    ):
        raise ValueError("Unexpected public finalizer source member")


def members(read: Callable[[str], bytes]) -> tuple[str, ...]:
    selected = list(FIXED_MEMBERS)
    for prefix, name in ((COMPONENT, "build.json"), (TEMPLATE, "template.json")):
        record = decode_object(read(prefix + name))
        for source in object_value(record.get("sources")):
            source_name(source)
            selected.append(prefix + "source-snapshot/" + source)
    return tuple(selected)


def validate(
    read: Callable[[str], bytes], independent_review_sha256: str | None = None
) -> dict[str, object]:
    """Package consistency only unless the caller supplies its independent anchor.

    Neither mode grants a device operation or claims new transaction execution.
    """
    from finalizer import loader_template, template_qualification
    from finalizer.admission import MAX_PACKAGE
    from finalizer.build_finalizer import validate_component_scope
    from tools.axrt import parse
    from tools.model_deploy_journal import sha

    raw = read(PROGRAM)
    if not 0 < len(raw) <= 1024 * 1024:
        raise ValueError("Bounded existing program qualification required")
    program = decode_object(raw)
    if program.get("schema") != template_qualification.PROGRAM_SCHEMA:
        raise ValueError("A separately reviewed immutable uninstall program is required")
    review = bytes.fromhex(str_value(program.get("review_hex")))
    # Distribution verification checks preserved linkage only. Manager must pass
    # the separate release/launcher anchor; a selected package cannot choose it.
    selected, facts = template_qualification.validate_program(
        program, independent_review_sha256 if independent_review_sha256 is not None else sha(review)
    )
    component_raw, template_raw = read(COMPONENT + "build.json"), read(TEMPLATE + "template.json")
    if component_raw != bytes.fromhex(
        str_value(program["component_receipt_hex"])
    ) or template_raw != bytes.fromhex(str_value(program["template_receipt_hex"])):
        raise ValueError("Public finalizer lost its exact reviewed component or template")
    component = decode_object(component_raw)
    revision = int_value(facts["revision"])
    validate_component_scope(component, revision, revision == 17818)
    addon, elf = read(TEMPLATE + "addon.bin"), read(TEMPLATE + "addon.elf")
    if (
        parse(read(COMPONENT + "purge-core.axrt")) != component.get("axrt")
        or sha(read(COMPONENT + "purge-core.elf")) != facts["component_elf_sha256"]
        or sha(addon) != facts["template_binary_sha256"]
        or len(addon) != facts["template_binary_bytes"]
        or sha(elf) != facts["template_elf_sha256"]
    ):
        raise ValueError("Public finalizer binaries differ from the preserved program proof")
    symbols, _ = loader_template._sections(elf, addon, revision)
    if symbols != selected["symbols"]:
        raise ValueError("Public finalizer template symbol map differs")
    from firmware.layout import image_layout

    base = image_layout(revision).addon_address
    for symbol, size in ((loader_template.DIMENSIONS, 8), (loader_template.PACKAGE, MAX_PACKAGE)):
        start = symbols[symbol] - base
        if not 0 <= start <= len(addon) - size or any(addon[start : start + size]):
            raise ValueError("Public finalizer template contains transaction data")
    for prefix, record in ((COMPONENT, component), (TEMPLATE, selected)):
        for name, digest in object_value(record["sources"]).items():
            source_name(name)
            data = read(prefix + "source-snapshot/" + name)
            if sha(data) != digest or data != (ROOT / name).read_bytes():
                raise ValueError("Public finalizer source differs: " + name)
    return facts


def collect(component: Path, template: Path, program: Path) -> dict[str, bytes]:
    def read(name: str) -> bytes:
        if name == PROGRAM:
            path = program
        elif name.startswith(COMPONENT):
            path = component / name.removeprefix(COMPONENT)
        elif name.startswith(TEMPLATE):
            path = template / name.removeprefix(TEMPLATE)
        else:
            raise ValueError("Unknown finalizer distribution member")
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError("A bounded regular finalizer distribution file is required")
        return path.read_bytes()

    entries = {name: read(name) for name in members(read)}
    validate(entries.__getitem__)
    return entries
