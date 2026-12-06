"""Typed records shared by read-only model observers.

Optional fields describe observations that exist only at particular original
function boundaries. They are not defaults or substitutes for missing evidence.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol, TypedDict

from apps.tools.make_installer import ExpectedCall
from tools.model_protocol import RunStop


class MemoryReader(Protocol):
    def read(self, address: int, size: int) -> bytes: ...


class ObserverRSP(MemoryReader, Protocol):
    seq: int

    def reg(self, index: int) -> int: ...
    def regs(self) -> dict[str, int]: ...
    def word(self, address: int) -> int: ...
    def bp(self, address: int, enabled: bool = True, /) -> None: ...
    def command(self, body: str) -> str: ...
    def run(self, seconds: float) -> RunStop: ...
    def wait_running(self, seconds: float) -> RunStop: ...
    def system_registers(self) -> dict[str, str]: ...


type MemoryHex = str | dict[str, str]


class Snapshot(TypedDict, total=False):
    registers: dict[str, int]
    thread: int
    allocation_count: int
    wire_seq: int
    code_hex: MemoryHex
    kind: str
    name: str
    address: int


class Capture(TypedDict, total=False):
    address: int
    requested_bytes: int
    limit_bytes: int
    captured_bytes: int
    truncated: bool
    hex: str
    sha256: str
    unavailable: str | dict[str, str]
    value: int
    text: str
    prefix_hex: str
    terminated: bool
    bytes: int


class HandleState(TypedDict, total=False):
    table_pointer: Capture
    table_count: Capture
    typed_directory_flag: Capture
    record_bytes: int
    unavailable: str
    current_directory: Capture
    handle: int
    opened_handle: Capture
    handle_unavailable: str


class StorageState(TypedDict, total=False):
    file_id: int
    buffer: int
    capacity: int
    bytes_pointer: Capture
    write_data: Capture
    operation: int
    argument: int
    receipt_pointer: Capture
    catalog_address: int
    path: Capture
    mode: Capture
    handles_before: HandleState
    handles_after: HandleState
    byte_count: Capture
    count_within_capacity: bool
    read_data: Capture
    receipt: Capture
    catalog: Capture
    records_address: int
    slot_count: int
    extent: dict[str, int]
    records_unavailable: str
    records: Capture


class ScopeState(TypedDict, total=False):
    address: int
    unavailable: str | dict[str, str]
    magic: int | MemoryHex
    hex: str
    app_id: int
    owned_bytes: int
    next_token: int
    backend: int
    files: int
    blocks: int
    surface: int


class RuntimeInput(TypedDict):
    path: str
    build_dir: str
    sha256: str
    build_receipt_sha256: str
    header: tuple[int, ...]
    data: bytes
    symbols: dict[str, int]


class RuntimeModule(TypedDict):
    base: int
    entry: int
    version: int
    file_sha256: str
    image_bytes: int
    image_sha256: str
    expected_relocated_sha256: str
    relocation_matches: bool
    bss_bytes: int
    fresh_bss_zero: bool


class LoadedImage(TypedDict):
    app_id: int
    version: int
    image_bytes: int
    bss_bytes: int
    entry_offset: int
    allocation: int
    base: int
    stack_bottom: int
    stack_top: int
    allocation_bytes: int


class CatalogApp(TypedDict, total=False):
    index: int
    address: int
    name: str
    flags: int
    type: int
    schema: int
    body: int
    class_descriptor: int
    object_prefix_hex: str
    body_header: list[int]
    body_header_hex: str
    body_hex: str


class CatalogUI(TypedDict, total=False):
    surface: int
    widget: int
    is_apps_catalog: bool
    name_provider: int
    sort_mode: int
    selected_row: int
    row_addresses: list[int]
    selected_address: int
    selected_name: str
    selected_type: int


class CatalogSnapshot(TypedDict, total=False):
    manager: int
    count: int
    current_app: int
    view: int
    apps: list[CatalogApp]
    ui: CatalogUI


ReturnSnapshot = TypedDict("ReturnSnapshot", {"return": Snapshot}, total=False)


class Call(ReturnSnapshot, total=False):
    id: int
    name: str
    address: int
    entry: Snapshot
    return_address: int
    return_signed: int
    return_u32: int
    preserved: dict[str, bool]
    storage_barrier: dict[str, object]
    storage: StorageState
    boot_api_hex: MemoryHex
    request_hex: MemoryHex
    module: RuntimeModule | None
    result_object_hex: MemoryHex
    read_data: Capture
    write_data: Capture
    scope_before: ScopeState
    scope_after: ScopeState
    scope_before_hex: str | None
    scope_after_hex: str | None
    management_result_hex: MemoryHex
    meta_after_hex: MemoryHex
    payload_bytes_hex: MemoryHex
    payload_pointer_hex: MemoryHex
    image_struct_hex: str
    loaded_image: LoadedImage
    image_hex: MemoryHex
    bss_hex: MemoryHex
    trace_address: int
    trace_after_hex: MemoryHex
    app_result_hex: MemoryHex
    g0_address: int
    g0_after_hex: MemoryHex
    bss_after_hex: MemoryHex
    catalog_after: CatalogSnapshot
    descriptor_hex: MemoryHex
    command_name: str
    argument_objects: list[MemoryHex]
    payload_bytes: int
    payload_prefix_hex: MemoryHex
    meta_before_hex: MemoryHex
    status: int
    result_hex: MemoryHex
    app_address: int
    stack_top: int
    first64_hex: MemoryHex
    api_hex: MemoryHex
    call_hex: MemoryHex
    g0_before_hex: MemoryHex
    system_registers_le: dict[str, str]
    catalog_before: CatalogSnapshot
    stack_arguments_hex: MemoryHex
    message: Capture
    metadata_info_hex: MemoryHex
    file_name: Capture
    surface_hex: MemoryHex


class Fingerprint(TypedDict, total=False):
    address: int
    bytes: int
    sha256: str
    name: str
    profile: str
    read_error: str
    expected_sha256: str | None
    deferred: bool
    reason: str
    verified: bool


class GuardEvent(TypedDict, total=False):
    address: int
    name: str
    wire_seq_before: int
    wire_seq: int
    result: Fingerprint
    error: str
    before_registers: dict[str, int]
    after_registers: dict[str, int]
    prefetch_abort_observed: bool
    breakpoint_rearmed: bool
    step_reply: str
    step_wire_seq: int


class EntryVerification(TypedDict):
    enabled: bool
    results: list[GuardEvent]
    failures: list[GuardEvent]
    deferrals: list[GuardEvent]


type EntryGuard = Callable[[ObserverRSP, int], Fingerprint]


class PersistenceWatch(TypedDict):
    functions: dict[int, str]
    checkpoints: dict[int, str]
    first_id: int
    start_wire_seq: int
    max_observations: int
    observations: int
    budget_exhausted: bool
    points: list[Snapshot]
    entry_verification: EntryVerification


class FunctionObservation(TypedDict):
    address: int
    completed: list[Call]
    pending: list[Call]


class CheckpointObservation(TypedDict):
    address: int
    observations: list[Snapshot]


class PersistenceStatus(TypedDict, total=False):
    schema: str
    first_id: int
    start_wire_seq: int
    current_wire_seq: int
    max_observations: int
    observations: int
    budget_exhausted: bool
    entry_verification: EntryVerification
    functions: dict[str, FunctionObservation]
    checkpoints: dict[str, CheckpointObservation]
    pending: list[Call]
    cold_persistence_verified: bool


class SaveProfile(TypedDict):
    schema: str
    profile: str
    firmware_revision: int
    source_stock_sb_sha256: str
    source_hvmi_sha256: str
    candidate_section_sha256: dict[str, str]
    static_verified_spans: list[Fingerprint]
    verified_spans: list[Fingerprint]
    deferred_live_spans: list[Fingerprint]
    live_entry_verification_required: bool
    read_only: bool


class SaveAssessment(TypedDict, total=False):
    schema: str
    profile: str
    completed: bool
    successful: bool
    cold_persistence_verified: bool
    checks: dict[str, bool]
    issues: list[str]
    drive_results: list[dict[str, int]]
    scope: str
    prefetch_deferrals: int
    boundaries: dict[str, int]


class ProgramSelection(TypedDict, total=False):
    manager: int
    surface: int
    widget: int
    wire_seq: int
    is_program_catalog: bool
    key_callback: int
    name_callback: int
    count: int
    array: int
    selected_row: int
    sort_enabled: bool
    target_row: int
    program_index: int
    program: int
    name: str
    source_address: int
    compiled_address: int
    source_utf16_sha256: str
    source_in_memory_matches: bool


class StreamPackage(TypedDict):
    kind: str
    sha256: str
    file_bytes: int
    app_id: int | None
    version: int


class VerifiedPackage(StreamPackage):
    parts: int
    reconstructed_sha256_matches: bool
    header_identity_matches: bool
    crc_valid: bool


class StreamPart(TypedDict):
    name: str
    index: int
    count: int
    package_sha256: str
    expected_result: int
    expected_calls: list[ExpectedCall]
    source: str
    source_sha256: str
    source_utf16_bytes: int


class VerifiedPart(StreamPart):
    source_path: Path
    source_text: str
    package_kind: str


class VerifiedStream(TypedDict):
    path: str
    manifest_sha256: str
    name: str
    packages: list[VerifiedPackage]
    parts: list[VerifiedPart]


class ChainDriver(TypedDict):
    name: str
    helpers: list[str]
    source: str
    source_sha256: str
    source_utf16_bytes: int
    expected_result: int
    expected_calls: list[ExpectedCall]


class VerifiedDriver(ChainDriver):
    source_path: Path
    source_text: str


class VerifiedChain(VerifiedStream):
    part_bytes: int
    driver: VerifiedDriver
