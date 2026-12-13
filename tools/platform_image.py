"""Portable, compiler-free Bootstrap image inputs inside the existing platform archive."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from tools.json_data import decode_object, object_value, str_value

# TargetProof reopens these maintained sources in the frozen Manager as well.
BOOTSTRAP_SOURCES = (
    "bootstrap/build.py",
    "bootstrap/include/aspex_boot.h",
    "bootstrap/include/ax_sha256.h",
    "bootstrap/src/call.S",
    "bootstrap/src/gateway.c",
    "bootstrap/src/runtime.c",
    "bootstrap/src/recovery.c",
    "bootstrap/src/maintenance.c",
    "bootstrap/src/sha256.c",
    "bootstrap/src/startup.S",
    "bootstrap/src/internal.h",
    "bootstrap/src/home_input.c",
    "bootstrap/src/home_input19148.c",
    "bootstrap/src/home_input.h",
    "integration/entry.S",
    "integration/layout.ld",
    "integration/stock_memory.c",
    "integration/stock_memory.h",
    "integration/stock_storage.c",
    "integration/stock_storage.h",
    "integration/stock_value.c",
    "integration/stock_value.h",
    "integration/support.c",
    "catalog/src/platform_entry.c",
    "catalog/src/shortcut.c",
    "catalog/src/shim_class.c",
    "catalog/src/shim_ui.c",
    "catalog/src/shim_transfer.S",
    "catalog/include/ax_catalog.h",
    "catalog/tools/build_hooks.py",
    "services/include/aspex.h",
    "services/include/stock19148_profile.h",
    "services/include/stock17818_profile.h",
    "services/include/stock_profile.h",
    "firmware/layout.py",
    "firmware/compatibility.py",
    "firmware/profiles/rev17818.json",
    "firmware/profiles/rev19148.json",
    "sdk/include/aspex_text.h",
)
RECIPE_BOOTSTRAP = "installation/bootstrap-build.json"
RECIPE_RUNTIME = "installation/recovery-runtime-build.json"
RECIPE_SOURCE = "installation/source-snapshot/"
RECIPE_CANDIDATE = "installation/candidate.json"


def validate(read: Callable[[str], bytes]) -> dict[str, object]:
    """Validate exact receipts and source bytes; this grants no deployment permission."""
    from bootstrap.build import verify_recovery_scope
    from tools.axrt import parse
    from tools.model_deploy_journal import sha

    bootstrap = decode_object(read(RECIPE_BOOTSTRAP))
    runtime_raw = read(RECIPE_RUNTIME)
    runtime = decode_object(runtime_raw)
    module = read("runtime/aspex-runtime.axrt")
    binary = read("bootstrap/addon.bin")
    elf = read("bootstrap/addon.elf")
    revision = bootstrap.get("stock_revision")
    if (
        bootstrap.get("schema") != "aspex.bootstrap.build.v1"
        or revision not in (17818, 19148)
        or bootstrap.get("binary_sha256") != sha(binary)
        or bootstrap.get("binary_bytes") != len(binary)
        or bootstrap.get("elf_sha256") != sha(elf)
        or bootstrap.get("runtime_linked") is not False
        or bootstrap.get("applications_linked") != []
    ):
        raise ValueError("Platform image recipe differs from its exact Bootstrap")
    assert isinstance(revision, int)
    embedded = object_value(bootstrap.get("recovery_runtime"))
    if embedded.get("sha256") != sha(module) or embedded.get("bytes") != len(module):
        raise ValueError("Platform image recipe has a different recovery Runtime")
    if revision == 17818 and embedded.get("build_receipt_sha256") != sha(runtime_raw):
        raise ValueError("Platform image recipe lost its original Runtime build receipt")
    verify_recovery_scope(module, runtime, revision, revision == 17818)
    if parse(module)["firmware_revision"] != revision:
        raise ValueError("Platform image recipe revisions differ")
    sources = object_value(bootstrap.get("sources"))
    if not sources or not sources.keys() <= set(BOOTSTRAP_SOURCES):
        raise ValueError("Unsupported or empty Bootstrap source closure")
    for name, expected in sources.items():
        if sha(read(RECIPE_SOURCE + name)) != str_value(expected):
            raise ValueError("Platform image recipe source differs: " + name)
    return bootstrap


def check_candidate_record(raw: bytes, bootstrap_raw: bytes) -> None:
    """Check published receipt linkage; independent review remains a Manager input."""
    from tools.model_deploy_journal import sha
    from tools.windows_backup import digest_string

    candidate, bootstrap = decode_object(raw), decode_object(bootstrap_raw)
    if (
        candidate.get("schema")
        not in ("aspex.runtime.stock-image.v1", "aspex.runtime.qualified-image.v1")
        or candidate.get("status") != "built-and-verified"
        or candidate.get("stock_revision") != bootstrap.get("stock_revision")
        or candidate.get("build_receipt_sha256") != sha(bootstrap_raw)
        or candidate.get("original_sha256") != bootstrap.get("original_firmware_sha256")
    ):
        raise ValueError("Published Runtime proof differs from exact reconstruction inputs")
    digest_string(candidate.get("candidate_sha256"))


def collect(build_dir: Path, source_root: Path) -> dict[str, bytes]:
    """Keep byte-exact receipts; their recorded compiler paths are never executed."""
    from tools.model_deploy_journal import sha

    bootstrap_raw = (build_dir / "bootstrap/build.json").read_bytes()
    bootstrap = decode_object(bootstrap_raw)
    selected = build_dir / "bootstrap/recovery-runtime-build.json"
    runtime_raw = (
        selected if selected.is_file() else build_dir / "runtime-build/build.json"
    ).read_bytes()
    entries = {RECIPE_BOOTSTRAP: bootstrap_raw, RECIPE_RUNTIME: runtime_raw}
    for name, digest in object_value(bootstrap.get("sources")).items():
        if name not in BOOTSTRAP_SOURCES:
            raise ValueError("Unsupported Bootstrap source: " + name)
        frozen = build_dir / "bootstrap/source-snapshot" / name
        data = frozen.read_bytes()
        if sha(data) != digest or data != (source_root / name).read_bytes():
            raise ValueError("Bootstrap reconstruction source changed: " + name)
        entries[RECIPE_SOURCE + name] = data
    supplied = {
        **entries,
        "bootstrap/addon.bin": (build_dir / "bootstrap/addon.bin").read_bytes(),
        "bootstrap/addon.elf": (build_dir / "bootstrap/addon.elf").read_bytes(),
        "runtime/aspex-runtime.axrt": (build_dir / "runtime/aspex-runtime.axrt").read_bytes(),
    }
    validate(supplied.__getitem__)
    return entries
